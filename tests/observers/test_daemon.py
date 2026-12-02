"""Tests for the Watchtower daemon ().

The observer goes from pure logic to a periodic service: an
interruptible loop that restores the persisted bus, scans for drift
and publishes actions — the missing piece of the night sprint.
"""
import threading
import time
from pathlib import Path

import pytest

from melian.core.bus import EventBus, persist_bus
from melian.observers.daemon import WatchtowerDaemon, DaemonState
from melian.observers.watchtower import WatchtowerAction


def bus_con_deriva(tmp_path: Path, n_repeticiones: int = 12) -> Path:
    """Creates a persisted bus with an injected loop (real drift)."""
    bus = EventBus()
    for _ in range(n_repeticiones):
        bus.emit("step.attempted", contract_id="C-X", agent_id="ag-x",
                 payload={"action": "bucle"})
    path = persist_bus(bus, tmp_path / "bus.jsonl")
    return path


def bus_sano(tmp_path: Path) -> Path:
    bus = EventBus()
    bus.emit("contract.started", contract_id="C-OK", agent_id="ag-1")
    bus.emit("checkpoint.reached", contract_id="C-OK", agent_id="ag-1", payload={"step": 1})
    bus.emit("contract.completed", contract_id="C-OK", agent_id="ag-1")
    return persist_bus(bus, tmp_path / "bus.jsonl")


class TestBasicDaemon:
    def test_the_daemon_starts_and_stops_cleanly(self, tmp_path):
        path = bus_sano(tmp_path)
        d = WatchtowerDaemon(bus_path=path, interval_s=0.01)
        d.start()
        assert d.state() is DaemonState.RUNNING
        d.stop()
        assert d.state() is DaemonState.STOPPED

    def test_runs_periodic_cycles(self, tmp_path):
        """The loop runs: after N cycles, the counter grows."""
        path = bus_sano(tmp_path)
        d = WatchtowerDaemon(bus_path=path, interval_s=0.01)
        d.start()
        time.sleep(0.15)  # varios ciclos
        ciclos = d.cycles()
        d.stop()
        assert ciclos >= 3, f"esperaba >=3 ciclos, hubo {ciclos}"

    def test_stop_is_clean_the_bus_is_not_corrupted(self, tmp_path):
        """stop() finishes the cycle in progress without breaking the file."""
        path = bus_sano(tmp_path)
        d = WatchtowerDaemon(bus_path=path, interval_s=0.01)
        d.start()
        time.sleep(0.05)
        d.stop()  # interrupcion a mitad de ciclo
        d.join(timeout=2)
        # the file is still intact and restorable
        from melian.core.bus import restore_bus
        r = restore_bus(path)
        assert len(r.history_for("C-OK")) == 3


class TestServiceDetection:
    def test_detects_injected_drift_and_acts(self, tmp_path):
        """E2E: real drift in a real file -> corrective action published."""
        path = bus_con_deriva(tmp_path)
        acciones = []
        d = WatchtowerDaemon(bus_path=path, interval_s=0.02,
                             on_action=acciones.append)
        d.start()
        time.sleep(0.2)
        d.stop()
        assert acciones, "el daemon debio actuar ante la deriva inyectada"
        assert any(v.action is WatchtowerAction.HALT for v in acciones)

    def test_healthy_bus_generates_no_false_positives(self, tmp_path):
        path = bus_sano(tmp_path)
        acciones = []
        d = WatchtowerDaemon(bus_path=path, interval_s=0.02,
                             on_action=acciones.append)
        d.start()
        time.sleep(0.15)
        d.stop()
        assert acciones == []

    def test_the_action_is_published_on_the_persisted_bus(self, tmp_path):
        """The corrective action is recorded on disk (receipts)."""
        path = bus_con_deriva(tmp_path)
        d = WatchtowerDaemon(bus_path=path, interval_s=0.02)
        d.start()
        time.sleep(0.2)
        d.stop()
        from melian.core.bus import restore_bus
        r = restore_bus(path)
        tipos = [e.type_ for e in r.history_for("C-X")]
        assert "watchtower.halt" in tipos

    def test_does_not_reprocess_what_was_already_acted_on(self, tmp_path):
        """A loop already HALTed does not fire infinite HALTs: idempotent."""
        path = bus_con_deriva(tmp_path)
        d = WatchtowerDaemon(bus_path=path, interval_s=0.02)
        d.start()
        time.sleep(0.25)
        d.stop()
        from melian.core.bus import restore_bus
        r = restore_bus(path)
        # exactly one halt per finding, not one per cycle
        assert [e.type_ for e in r.history_for("C-X")].count("watchtower.halt") == 1
