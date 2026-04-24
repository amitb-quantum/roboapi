"""
Log watcher — the standalone, runnable entry point for the event-driven agent.

What it does:
  1. SSHes to the HNAS cluster (reuses SSHConnector)
  2. Runs `event-log-show --from <N-days-ago> --all --explain` on every
     cluster node listed in --nodes
  3. Parses each node's output into structured Events
  4. Loads the overlay dictionary from logs/events.yaml
  5. Correlates events into Incidents
  6. Prints a ranked incident report to the console

No LLM yet. This is the "agent can already tell you what's wrong before
we add AI" milestone. Running this is itself demo-able.

Usage:
    python log_watcher.py                         # last 7 days, both nodes
    python log_watcher.py --days 30               # last 30 days
    python log_watcher.py --nodes 1               # only node 1
    python log_watcher.py --json                  # JSON output for piping
    python log_watcher.py --min-severity Warning  # skip Info-only incidents
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv

from connectors.base import SSHConnector
from logs.parser import Event, parse_event_log, _SEVERITY_RANK
from logs.correlator import EventOverlay, Incident, correlate


# ---------------------------------------------------------------------------
# Overlay loading
# ---------------------------------------------------------------------------

def load_overlays(path: Path) -> dict[str, EventOverlay]:
    """Load logs/events.yaml into a dict keyed by event code."""
    if not path.exists():
        print(f"  [warn] overlay file not found at {path} — running with no overlays",
              file=sys.stderr)
        return {}
    with path.open() as f:
        data = yaml.safe_load(f) or {}
    raw = data.get("overlays", {}) or {}
    overlays: dict[str, EventOverlay] = {}
    for code, fields in raw.items():
        overlays[str(code)] = EventOverlay(
            code=str(code),
            name=fields.get("name"),
            category=fields.get("category", "unknown"),
            playbook=fields.get("playbook"),
            resource_regex=fields.get("resource_regex"),
            severity_override=fields.get("severity_override"),
            correlates_with=fields.get("correlates_with", []) or [],
            dedup_window_hours=fields.get("dedup_window_hours"),
        )
    return overlays


# ---------------------------------------------------------------------------
# Log collection
# ---------------------------------------------------------------------------

async def fetch_events_for_node(conn: SSHConnector, node: int,
                                since: datetime) -> list[Event]:
    """Fetch and parse the event log for one cluster node."""
    # HNAS expects the --from argument without timezone, in local cluster time.
    # For our purposes we pass naive ISO — HNAS will interpret it in its tz.
    since_str = since.strftime("%Y-%m-%d %H:%M:%S")
    cmd = (
        f'event-log-show --from "{since_str}" --all --explain '
        f'--clusternode {node} --max-events 2000'
    )
    result = await conn.run(cmd, timeout=60.0)
    if not result.ok:
        print(f"  [warn] node {node} fetch failed: "
              f"exit={result.exit_code} stderr={result.stderr[:200]}",
              file=sys.stderr)
        return []
    events = parse_event_log(result.stdout, cluster_node=node)
    return events


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

_SEVERITY_COLOR = {
    "Severe": "\033[31m",       # red
    "Warning": "\033[33m",      # yellow
    "Information": "\033[36m",  # cyan
    "Info": "\033[36m",
}
_RESET = "\033[0m"


def _fmt_severity(sev: str, use_color: bool) -> str:
    label = f"[{sev:>7}]"
    if not use_color:
        return label
    return f"{_SEVERITY_COLOR.get(sev, '')}{label}{_RESET}"


def _fmt_timerange(first: datetime, last: datetime) -> str:
    if first == last:
        return first.strftime("%Y-%m-%d %H:%M")
    if first.date() == last.date():
        return f"{first.strftime('%Y-%m-%d %H:%M')} → {last.strftime('%H:%M')}"
    return f"{first.strftime('%Y-%m-%d')} → {last.strftime('%Y-%m-%d')}"


def print_incident_report(incidents: list[Incident], use_color: bool,
                          min_rank: int) -> None:
    visible = [i for i in incidents if _SEVERITY_RANK.get(i.severity, 0) >= min_rank]

    print()
    print("=" * 78)
    print(f" HNAS Event-Driven Incident Report — {len(visible)} incident"
          f"{'s' if len(visible) != 1 else ''}")
    print("=" * 78)

    if not visible:
        print("\n  Nothing to report at the requested severity. Cluster is quiet.\n")
        return

    for i, incident in enumerate(visible, 1):
        sev = _fmt_severity(incident.severity, use_color)
        name = incident.name or f"code {incident.primary_code}"
        nodes = ",".join(str(n) for n in sorted(incident.cluster_nodes)) or "?"
        print(f"\n{i}. {sev}  {name}  [{incident.category}]")
        print(f"     code {incident.primary_code} · "
              f"{incident.count}× · "
              f"node(s) {nodes} · "
              f"{_fmt_timerange(incident.first_seen, incident.last_seen)}")
        print(f"     → {incident.representative_message}")
        if incident.cause:
            print(f"     CAUSE:      {incident.cause}")
        if incident.resolution:
            print(f"     RESOLUTION: {incident.resolution}")
        if incident.playbook:
            print(f"     ↪ playbook: {incident.playbook}")

    print()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main(args: argparse.Namespace) -> int:
    load_dotenv()

    try:
        conn = SSHConnector(
            host=os.environ["HNAS_SMU_HOST"],
            username=os.environ["HNAS_SMU_USER"],
            password=os.environ.get("HNAS_SSH_PASSWORD"),
            key_path=os.environ.get("HNAS_SSH_KEY") or None,
        )
    except KeyError as e:
        print(f"  [error] missing env var {e} — check your .env", file=sys.stderr)
        return 2

    overlays_path = Path(__file__).parent / "logs" / "events.yaml"
    overlays = load_overlays(overlays_path)
    if not args.json:
        print(f"  loaded {len(overlays)} event overlays from {overlays_path.name}",
              file=sys.stderr)

    since = datetime.now() - timedelta(days=args.days)
    all_events: list[Event] = []
    for node in args.nodes:
        if not args.json:
            print(f"  fetching node {node} events since "
                  f"{since.strftime('%Y-%m-%d %H:%M')}...",
                  file=sys.stderr)
        events = await fetch_events_for_node(conn, node, since)
        if not args.json:
            print(f"    got {len(events)} events", file=sys.stderr)
        all_events.extend(events)

    await conn.close()

    incidents = correlate(all_events, overlays)
    min_rank = _SEVERITY_RANK.get(args.min_severity, 0)

    if args.json:
        visible = [
            i.to_dict() for i in incidents
            if _SEVERITY_RANK.get(i.severity, 0) >= min_rank
        ]
        json.dump({
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "window_days": args.days,
            "nodes": args.nodes,
            "total_events": len(all_events),
            "incident_count": len(visible),
            "incidents": visible,
        }, sys.stdout, indent=2)
        print()
    else:
        print_incident_report(incidents, use_color=sys.stdout.isatty(),
                              min_rank=min_rank)

    return 0


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--days", type=int, default=7,
                   help="look back window in days (default 7)")
    p.add_argument("--nodes", type=int, nargs="+", default=[1, 2],
                   help="cluster node IDs to poll (default: 1 2)")
    p.add_argument("--min-severity", default="Information",
                   choices=["Information", "Warning", "Severe"],
                   help="minimum severity to report (default Information)")
    p.add_argument("--json", action="store_true",
                   help="emit JSON instead of a human-readable report")
    return p.parse_args()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(_parse_args())))
