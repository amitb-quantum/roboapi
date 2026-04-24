"""
HNAS event-log-show parser.

Handles both the plain output format and the --explain augmented format
where each event is followed by indented CAUSE: and RESOLUTION: lines.

Observed format on Zanzibar:

    8462 Warning     2026-04-23 08:00:00-07:00 1 [ zanzibar-smu ] The SMU does not have an email alert profile...
        CAUSE:      An email alert profile relating to a managed server must be applied...
        RESOLUTION: Go to an SMTP Email Profile page and apply a profile to the SMU.

Also gracefully ignores separator lines like:

    ****** Current time : 2026-04-23 20:17:20-07:00 ******
    Event log for Cluster Node 2
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


# <code> <severity> <ISO-timestamp-with-tz> <node_id> <message...>
_EVENT_HEADER = re.compile(
    r"^(\d+)\s+"
    r"(\S+)\s+"
    r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2})\s+"
    r"(\S+)\s+"
    r"(.+)$"
)
_CAUSE = re.compile(r"^\s+CAUSE:\s+(.+)$")
_RESOLUTION = re.compile(r"^\s+RESOLUTION:\s+(.+)$")
_SEPARATOR = re.compile(r"^\*+")
_LOG_HEADER = re.compile(r"^Event log for Cluster Node", re.IGNORECASE)
_CONTINUATION = re.compile(r"^\s{16,}(\S.*)$")  # >=16 leading spaces = cont of CAUSE/RES


_SEVERITY_RANK = {
    "Information": 0, "Info": 0,
    "Warning": 1,
    "Severe": 2, "Error": 2,
}


@dataclass
class Event:
    """A single parsed event-log entry."""
    code: str
    severity: str
    timestamp: datetime
    node_id: str                         # the node ID as printed in the line
    message: str
    cluster_node: Optional[int] = None   # which cluster node we *fetched* from
    cause: Optional[str] = None          # from --explain
    resolution: Optional[str] = None     # from --explain

    @property
    def severity_rank(self) -> int:
        return _SEVERITY_RANK.get(self.severity, 0)

    @property
    def is_actionable(self) -> bool:
        """Warning or worse — worth investigating."""
        return self.severity_rank >= 1


def parse_event_log(text: str, cluster_node: Optional[int] = None) -> list[Event]:
    """
    Parse the output of `event-log-show` (with or without --explain).

    Args:
        text: raw stdout from event-log-show
        cluster_node: the cluster node the log was fetched from (tagged into events)
    """
    events: list[Event] = []
    current: Optional[Event] = None
    last_added_to: Optional[str] = None  # "cause" or "resolution" for continuation support

    for raw in text.splitlines():
        if not raw.strip():
            last_added_to = None
            continue
        if _SEPARATOR.match(raw) or _LOG_HEADER.match(raw):
            continue

        # New event line
        m = _EVENT_HEADER.match(raw)
        if m:
            if current is not None:
                events.append(current)
            code, sev, ts_str, node_id, message = m.groups()
            try:
                # HNAS prints "YYYY-MM-DD HH:MM:SS-07:00" — swap space for T for fromisoformat
                ts = datetime.fromisoformat(ts_str.replace(" ", "T", 1))
            except ValueError:
                current = None
                last_added_to = None
                continue
            current = Event(
                code=code,
                severity=sev,
                timestamp=ts,
                node_id=node_id,
                message=message.strip(),
                cluster_node=cluster_node,
            )
            last_added_to = None
            continue

        # CAUSE line
        m = _CAUSE.match(raw)
        if m and current is not None:
            current.cause = m.group(1).strip()
            last_added_to = "cause"
            continue

        # RESOLUTION line
        m = _RESOLUTION.match(raw)
        if m and current is not None:
            current.resolution = m.group(1).strip()
            last_added_to = "resolution"
            continue

        # Continuation of previous CAUSE/RESOLUTION (wrapped long text)
        m = _CONTINUATION.match(raw)
        if m and current is not None and last_added_to:
            extra = m.group(1).strip()
            if last_added_to == "cause" and current.cause:
                current.cause = current.cause + " " + extra
            elif last_added_to == "resolution" and current.resolution:
                current.resolution = current.resolution + " " + extra
            continue

    if current is not None:
        events.append(current)
    return events
