"""Tests for durable bus persistence .

The harness state survives restarts: events are appended to
a .jsonl and the bus is rebuilt at startup. Plain text: the truth
readable without AI.
"""
import json
from pathlib import Path

import pytest

from melian.core.bus import EventBus, persist_bus, restore_bus


class TestPersistence:
    def test_events_are_written_to_disk(self, tmp_path: Path):
        bus = EventBus()
        bus.emit("contract.started", contract_id="C-1", agent_id="ag-1", payload={"p": 1})
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        assert path.exists()
        lines = path.read_text().strip().split("\n")
        assert len(lines) == 1
        registro = json.loads(lines[0])
        assert registro["type"] == "contract.started"
        assert registro["contract_id"] == "C-1"

    def test_complete_round_trip(self, tmp_path: Path):
        """Contract postcondition: persist and rebuild."""
        bus = EventBus()
        bus.emit("contract.started", contract_id="C-1", agent_id="ag-1")
        bus.emit("checkpoint.reached", contract_id="C-1", agent_id="ag-1", payload={"step": 1})
        bus.emit("contract.completed", contract_id="C-1", agent_id="ag-1")

        path = persist_bus(bus, tmp_path / "bus.jsonl")
        restaurado = restore_bus(path)

        # the correlated history survives
        hist = restaurado.history_for("C-1")
        assert [e.type_ for e in hist] == [
            "contract.started", "checkpoint.reached", "contract.completed"
        ]

    def test_rebuilt_bus_keeps_receiving_events(self, tmp_path: Path):
        """A 'restart' does not freeze the bus: the cycle continues."""
        bus = EventBus()
        bus.emit("e.1", contract_id="C-1", agent_id="ag-1")
        path = persist_bus(bus, tmp_path / "bus.jsonl")

        restaurado = restore_bus(path)
        recibidos = []
        restaurado.subscribe("e.*", recibidos.append)
        restaurado.emit("e.2", contract_id="C-1", agent_id="ag-1")

        assert len(recibidos) == 1
        assert len(restaurado.history_for("C-1")) == 2

    def test_the_sequence_and_timestamps_survive(self, tmp_path: Path):
        bus = EventBus()
        e1 = bus.emit("a.x", contract_id="C-1", agent_id="ag")
        e2 = bus.emit("b.y", contract_id="C-1", agent_id="ag")
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        r = restore_bus(path)
        hist = r.history_for("C-1")
        assert hist[0].sequence == e1.sequence
        assert hist[1].sequence == e2.sequence
        assert hist[0].event_id == e1.event_id  # identidad preservada

    def test_spans_exportable_after_restore(self, tmp_path: Path):
        """OL-1 keeps working after a restart."""
        bus = EventBus()
        bus.emit("x.y", contract_id="C-1", agent_id="ag", payload={"k": 1})
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        r = restore_bus(path)
        spans = r.export_spans()
        assert len(spans) == 1
        assert spans[0]["attributes"]["contract_id"] == "C-1"

    def test_missing_file_gives_empty_bus(self, tmp_path: Path):
        r = restore_bus(tmp_path / "no-existe.jsonl")
        assert r.export_spans() == []

    def test_corrupt_line_is_skipped_with_a_count(self, tmp_path: Path):
        """Robustness against truncated files: the healthy part is not lost."""
        path = tmp_path / "bus.jsonl"
        bus = EventBus()
        bus.emit("a.ok", contract_id="C-1", agent_id="ag")
        persist_bus(bus, path)
        # corruption: append a broken line at the end
        with open(path, "a") as f:
            f.write('{"json roto\n')
        r = restore_bus(path)
        # the healthy event survives, the corrupt one is discarded
        assert len(r.history_for("C-1")) == 1

    def test_crash_mid_write_truncates_the_last_line(self, tmp_path: Path):
        """Reviewer finding (): a crash during the
        append leaves a PARTIAL line at the end of the file. The
        restored bus must keep everything written before the crash."""
        path = tmp_path / "bus.jsonl"
        bus = EventBus()
        bus.emit("a.antes-del-crash", contract_id="C-1", agent_id="ag")
        bus.emit("b.antes-del-crash", contract_id="C-1", agent_id="ag")
        persist_bus(bus, path)
        # simulate a crash: the last line is cut in half
        contenido = path.read_text()
        path.write_text(contenido[: len(contenido) - 15])  # truncar la 2a linea

        r = restore_bus(path)
        hist = r.history_for("C-1")
        # the complete line (the 1st) survives; the truncated one is discarded
        assert [e.type_ for e in hist] == ["a.antes-del-crash"]
        # and the bus stays operational: new events can be appended
        # on top of the rebuilt history
        r.emit("c.despues-del-reinicio", contract_id="C-1", agent_id="ag")
        persist_bus(r, path)
        r2 = restore_bus(path)
        assert [e.type_ for e in r2.history_for("C-1")] == [
            "a.antes-del-crash", "c.despues-del-reinicio"
        ]
