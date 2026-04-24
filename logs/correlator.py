"""
Event correlator.

Turns a stream of raw events into a list of Incidents. An Incident is a
group of events that are "the same story" — e.g. the same warning firing
many times for the same resource.

Correlation is driven by a per-event-code overlay dictionary (events.yaml):

  - If the overlay defines a `resource_regex`, events with the same code
    that extract the same resource string are grouped together.
    (e.g. all "4026 ... Port 1 HPort 2" events merge into one incident
    regardless of how many times it fired.)

  - Otherwise, events with the same code AND the same exact message are
    grouped. This handles daily-repeat events like the SMU email profile
    warning that fires once per day with the identical message.

Incidents are ranked by:
  1. Severity (Severe > Warning > Info)
  2. Playbook presence (actionable incidents rank above informational)
  3. Recency of last occurrence
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from logs.parser import Event, _SEVERITY_RANK


@dataclass
class EventOverlay:
    """Per-code annotations layered on top of HNAS's built-in event info."""
    code: str
    name: Optional[str] = None
    category: str = "unknown"
    playbook: Optional[str] = None
    resource_regex: Optional[str] = None     # regex to extract resource signature
    severity_override: Optional[str] = None  # force a severity (e.g. demote noise)
    correlates_with: list[str] = field(default_factory=list)
    dedup_window_hours: Optional[float] = None


@dataclass
class Incident:
    signature: str
    primary_code: str
    name: Optional[str]
    category: str
    severity: str
    first_seen: datetime
    last_seen: datetime
    count: int
    representative_message: str
    cause: Optional[str]
    resolution: Optional[str]
    playbook: Optional[str]
    cluster_nodes: set[int]
    related_codes: set[str]
    events: list[Event]   # keep recent events for context

    def to_dict(self) -> dict:
        """JSON-friendly representation for downstream consumers (LLM, dashboards)."""
        return {
            "signature": self.signature,
            "primary_code": self.primary_code,
            "name": self.name,
            "category": self.category,
            "severity": self.severity,
            "first_seen": self.first_seen.isoformat(),
            "last_seen": self.last_seen.isoformat(),
            "count": self.count,
            "representative_message": self.representative_message,
            "cause": self.cause,
            "resolution": self.resolution,
            "playbook": self.playbook,
            "cluster_nodes": sorted(n for n in self.cluster_nodes if n is not None),
            "related_codes": sorted(self.related_codes),
        }


def _signature_for(event: Event, overlay: Optional[EventOverlay]) -> str:
    """Compute a grouping key for this event."""
    if overlay and overlay.resource_regex:
        m = re.search(overlay.resource_regex, event.message)
        if m:
            return f"{event.code}:{m.group(0)}"
    # Fallback: full message (handles daily-repeat-same-message patterns)
    return f"{event.code}:{event.message}"


def correlate(events: list[Event],
              overlays: dict[str, EventOverlay]) -> list[Incident]:
    """Group events into ranked incidents."""
    groups: dict[str, list[Event]] = defaultdict(list)
    for ev in events:
        overlay = overlays.get(ev.code)
        # Apply severity override if the overlay wants to demote/promote
        if overlay and overlay.severity_override:
            ev.severity = overlay.severity_override
        sig = _signature_for(ev, overlay)
        groups[sig].append(ev)

    incidents: list[Incident] = []
    for sig, group_events in groups.items():
        group_events.sort(key=lambda e: e.timestamp)
        first = group_events[0]
        last = group_events[-1]
        overlay = overlays.get(first.code)

        worst = max(group_events, key=lambda e: _SEVERITY_RANK.get(e.severity, 0))

        # Prefer cause/resolution from any event in the group that had --explain data
        cause = next((e.cause for e in group_events if e.cause), None)
        resolution = next((e.resolution for e in group_events if e.resolution), None)

        incidents.append(Incident(
            signature=sig,
            primary_code=first.code,
            name=overlay.name if overlay else None,
            category=overlay.category if overlay else "unknown",
            severity=worst.severity,
            first_seen=first.timestamp,
            last_seen=last.timestamp,
            count=len(group_events),
            representative_message=last.message,
            cause=cause,
            resolution=resolution,
            playbook=overlay.playbook if overlay else None,
            cluster_nodes={e.cluster_node for e in group_events if e.cluster_node is not None},
            related_codes={e.code for e in group_events},
            events=group_events[-5:],
        ))

    # Sort: severity desc, then playbook presence, then recency desc
    def sort_key(i: Incident):
        sev = _SEVERITY_RANK.get(i.severity, 0)
        has_playbook = 1 if i.playbook else 0
        recency = i.last_seen.timestamp()
        return (-sev, -has_playbook, -recency)

    incidents.sort(key=sort_key)
    return incidents
