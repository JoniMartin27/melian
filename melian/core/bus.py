"""Core event bus.

All communication goes through here, with correlation by contract_id
and agent identity on every event (ADR-0001). The
history lives in memory at this stage; durable persistence will be
added with the contract executor.
"""
from __future__ import annotations

import fnmatch
import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from uuid import uuid4


@dataclass(frozen=True)
class Event:
    """Event with mandatory correlation and identity."""
    type_: str                 # dot pattern: "contract.started"
    contract_id: str           # correlation (ADR-0001)
    agent_id: str              # who produces it
    payload: dict = field(default_factory=dict)
    timestamp: float = 0.0
    sequence: int = 0
    event_id: str = ""


class EventBus:
    """Publish/subscribe with wildcards and correlated history."""

    def __init__(self) -> None:
        self._subscribers: list[tuple[str, Callable[[Event], None]]] = []
        self._history: list[Event] = []
        self._seq = 0

    def subscribe(self, pattern: str, handler: Callable[[Event], None]) -> None:
        """Subscribes with a glob pattern: 'contract.*', 'checkpoint.*', '*'."""
        self._subscribers.append((pattern, handler))

    def emit(self, type_: str, contract_id: str, agent_id: str,
             payload: Optional[dict] = None) -> Event:
        self._seq += 1
        event = Event(
            type_=type_,
            contract_id=contract_id,
            agent_id=agent_id,
            payload=dict(payload or {}),
            timestamp=time.time(),
            sequence=self._seq,
            event_id=uuid4().hex[:12],
        )
        self._history.append(event)
        for pattern, handler in self._subscribers:
            if fnmatch.fnmatch(type_, pattern):
                handler(event)
        return event

    def history_for(self, contract_id: str) -> tuple:
        """History correlated by contract (for Watchtower, R6)."""
        return tuple(e for e in self._history if e.contract_id == contract_id)

    def export_spans(self) -> list[dict]:
        """Exports the history as OTel-like spans.

        A real OTel consumer can map name/attributes/timestamp directly
        to its span model.
        """
        return [
            {
                "name": e.type_,
                "attributes": {
                    "contract_id": e.contract_id,
                    "agent_id": e.agent_id,
                    **e.payload,
                },
                "timestamp": e.timestamp,
                "sequence": e.sequence,
                "event_id": e.event_id,
            }
            for e in self._history
        ]


#: Functional aliases for more declarative reads in the core.
def subscribe(bus: EventBus, pattern: str, handler: Callable[[Event], None]) -> None:
    bus.subscribe(pattern, handler)


def publish(bus: EventBus, event: Event) -> Event:
    """Re-publishes an already-built event (keeps its identity)."""
    bus._history.append(event)
    for pattern, handler in bus._subscribers:
        if fnmatch.fnmatch(event.type_, pattern):
            handler(event)
    return event


# ---------------------------------------------------------------------------
# Durable persistence 
# ---------------------------------------------------------------------------

def persist_bus(bus: "EventBus", path) -> "Path":
    """Appends the bus history to a .jsonl (append-only, plain text).

    One line per event: the file is readable without AI and auditable
    with diff. Returns the written path. Already-persisted events are
    not rewritten: each call adds only what is new since the last time.
    """
    from pathlib import Path as _P
    path = _P(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # how many events from this bus are already in the file: the
    # append-only approach relies on the increasing sequence
    already = getattr(bus, "_persisted_count", 0)
    nuevos = bus._history[already:]
    with open(path, "a", encoding="utf-8") as f:
        if path.exists() and path.stat().st_size > 0:
            # bug found by a crash test (): if the
            # file ends in a partial line (crash mid-write),
            # the append would stick to it. We guarantee a final
            # newline: the partial line stays isolated and is
            # discarded on restore.
            with open(path, "rb") as probe:
                probe.seek(-1, 2)
                if probe.read(1) != b"\n":
                    f.write("\n")
        for e in nuevos:
            f.write(json.dumps({
                "event_id": e.event_id,
                "type": e.type_,
                "contract_id": e.contract_id,
                "agent_id": e.agent_id,
                "payload": e.payload,
                "timestamp": e.timestamp,
                "sequence": e.sequence,
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
        # Reviewer finding (): "disk=truth" requires
        # fsync — without it, the page cache can lie after a machine
        # crash. flush pushes to libc; fsync pushes to disk.
        f.flush()
        os.fsync(f.fileno())
    bus._persisted_count = already + len(nuevos)
    return path


def restore_bus(path) -> "EventBus":
    """Rebuilds a bus from its .jsonl — state survives restarts.

    Corrupt lines (e.g. partial truncation) are discarded without
    losing the healthy ones. The returned bus is still a live bus: it
    receives new events and keeps its subscriptions.
    """
    from pathlib import Path as _P
    bus = EventBus()
    path = _P(path)
    if not path.exists():
        return bus
    max_seq = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue  # corrupt line: discarded, the healthy ones are not lost
            event = Event(
                event_id=str(data.get("event_id", "")),
                type_=str(data.get("type", "?")),
                contract_id=str(data.get("contract_id", "?")),
                agent_id=str(data.get("agent_id", "?")),
                payload=dict(data.get("payload", {})),
                timestamp=float(data.get("timestamp", 0.0)),
                sequence=int(data.get("sequence", 0)),
            )
            bus._history.append(event)
            max_seq = max(max_seq, event.sequence)
    bus._seq = max_seq
    bus._persisted_count = len(bus._history)
    return bus


# ---------------------------------------------------------------------------
# Bus rotation
# ---------------------------------------------------------------------------

def rotate_bus(path, max_bytes: int = 1_000_000) -> list:
    """Rotates the bus into size-based segments (reading degrades with large buses).

    The file is cut into ``<name>.NNN.jsonl`` segments ordered
    chronologically; the LAST one is the active one (it keeps receiving
    appends). Returns the list of ordered segments. Reading must
    use `restore_all(segments)`.

    No dependencies: rename + rewrite with fsync.
    """
    from pathlib import Path as _P
    path = _P(path)
    if not path.exists() or path.stat().st_size <= max_bytes:
        return [path]

    lines = path.read_text(encoding="utf-8").splitlines()
    # rebuild segments respecting whole lines
    segments_paths: list = []
    stem = path.name[:-len(".jsonl")] if path.name.endswith(".jsonl") else path.name
    parent = path.parent
    current: list = []
    current_size = 0
    idx = 0
    tmp_segments = []
    for line in lines:
        encoded = (line + "\n").encode("utf-8")
        if current_size and current_size + len(encoded) > max_bytes:
            tmp_segments.append(current)
            current = []
            current_size = 0
        current.append(line)
        current_size += len(encoded)
    if current:
        tmp_segments.append(current)

    for i, seg_lines in enumerate(tmp_segments):
        seg_path = parent / f"{stem}.{i:03d}.jsonl"
        with open(seg_path, "w", encoding="utf-8") as f:
            f.write("\n".join(seg_lines) + "\n")
            f.flush()
            import os as _os
            _os.fsync(f.fileno())
        segments_paths.append(seg_path)
    return segments_paths


def restore_all(segments) -> "EventBus":
    """Restores a list of bus segments as a single bus.

    Order = list order (chronological by construction). The returned
    bus is marked as persisted through the end: the next
    `persist_bus` on the active (last) segment only adds what is new.
    """
    if len(segments) == 1:
        return restore_bus(segments[0])
    bus = EventBus()
    max_seq = 0
    total = 0
    for s in segments:
        b = restore_bus(s)
        bus._history.extend(b._history)
        max_seq = max(max_seq, b._seq)
        total += len(b._history)
    bus._seq = max_seq
    bus._persisted_count = total
    return bus
