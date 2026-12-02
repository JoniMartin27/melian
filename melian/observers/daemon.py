"""Watchtower daemon: the observer as a periodic service.

.. note::
   Component of **Melian** (open source standard). This
   module turns the pure Watchtower logic into a real service
   that watches contracts unattended.

What it does, in one sentence
-----------------------------
A background loop that every ``interval_s`` seconds restores the
persisted event bus, looks for drift (loops, spend without progress,
stalled contracts) and publishes corrective actions (REPLAN / HALT /
NOTIFY_HUMAN) through the bus itself — leaving them recorded on disk.

Typical use
-----------
>>> from melian.observers.daemon import WatchtowerDaemon
>>> daemon = WatchtowerDaemon(bus_path=".melian/bus.jsonl", interval_s=60)
>>> daemon.start()          # runs in the background
>>> ...
>>> daemon.stop()           # clean stop: finishes the cycle in progress

Design
------
- **Restores, does not retain**: the daemon keeps no bus in memory
  between cycles; each cycle reads from disk (the single source of
  truth, the same one the executor and the contracts use).
- **Idempotent**: a finding already acted on is not reprocessed — the
  HALT itself, published to the bus, changes the history that the
  next scan sees.
- **Cleanly interruptible**: ``stop()`` signals and waits for the
  cycle in progress to finish (``join``); the file is never left
  half-written.
- **No dependencies**: a stdlib thread on top of the persisted EventBus.

Parameters
----------
bus_path
   Path to the bus ``.jsonl`` file (created by
   :func:`src.core.bus.persist_bus`).
interval_s
   Seconds between scan cycles.
on_action
   Optional callback (:class:`~src.observers.watchtower.WatchtowerVerdict`)
   invoked with each action — typically to notify a human.
"""
from __future__ import annotations

import threading
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from ..core.bus import persist_bus, restore_bus
from .watchtower import Watchtower, WatchtowerVerdict


class DaemonState(str, Enum):
    RUNNING = "running"
    STOPPED = "stopped"


class WatchtowerDaemon:
    """Periodic contract-watching service.

    See the module docstring for usage and design. Thread-safe in the
    minimal sense required: ``start``/``stop`` from the owner thread;
    the loop runs in its own stdlib daemonized thread.
    """

    def __init__(self, bus_path, interval_s: float = 60.0,
                 on_action: Optional[Callable[[WatchtowerVerdict], None]] = None,
                 stale_after_minutes: int = 120):
        if interval_s <= 0:
            raise ValueError("interval_s must be > 0")
        self._bus_path = Path(bus_path)
        self._interval_s = interval_s
        self._on_action = on_action
        self._stale_after = stale_after_minutes
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._state = DaemonState.STOPPED
        self._cycles = 0
        #: findings already acted on (contract_id, kind) — idempotency:
        #: a halted loop must not fire a HALT on every daemon
        #: cycle (finding discovered by a real E2E test)
        self._acted: set[tuple[str, str]] = set()

    # -- public API ----------------------------------------------------
    def start(self) -> None:
        """Starts the loop in the background (idempotent)."""
        if self._state is DaemonState.RUNNING:
            return
        self._stop_event.clear()
        self._state = DaemonState.RUNNING
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Requests a stop and waits for the cycle in progress (clean stop)."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._state = DaemonState.STOPPED

    def join(self, timeout: Optional[float] = None) -> None:
        """Waits for the thread to finish (Thread compatibility)."""
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def state(self) -> DaemonState:
        return self._state

    def cycles(self) -> int:
        """Scan cycles completed since startup."""
        return self._cycles

    # -- loop interno ----------------------------------------------------
    def _run(self) -> None:
        """The cycle: wait -> restore -> scan -> act -> persist.

        Each iteration rebuilds the bus from disk (see the module
        docstring: restore, do not retain) and persists the actions at
        the end — so a stop midway never leaves the file corrupt:
        either the whole cycle, or none.
        """
        while not self._stop_event.is_set():
            self._stop_event.wait(0)  # yield the initial slice
            try:
                self._cycle()
            except Exception:
                # the daemon never dies from a failed cycle: it goes on
                # at the next interval (service resilience)
                pass
            self._cycles += 1
            if self._stop_event.wait(self._interval_s):
                break  # stop signaled during the wait: clean exit

    def _cycle(self) -> None:
        # 1) restore: disk is the source of truth
        bus = restore_bus(self._bus_path)
        # 2) scan for drift over the real state
        watchtower = Watchtower(bus)
        findings = watchtower.scan(stale_after_minutes=self._stale_after)
        # 3) act only on NEW findings (idempotency: what was
        #    already halted in earlier cycles is not reprocessed)
        nuevos = [f for f in findings
                  if (f.contract_id, f.kind) not in self._acted]
        verdicts = watchtower.enforce(nuevos)
        for f in nuevos:
            self._acted.add((f.contract_id, f.kind))
        for v in verdicts:
            if self._on_action:
                self._on_action(v)
        # 4) persist: the actions are recorded on disk
        if verdicts:
            persist_bus(bus, self._bus_path)
