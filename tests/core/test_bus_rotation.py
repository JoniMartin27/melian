"""Tests for persisted bus rotation.

Reviewer finding (): the restore is O(n) per daemon
cycle and degrades with large buses. Solution: segmentation —
the bus is cut into size-based segments, the active one stays
append-only, and reading restores ALL segments as one.
"""
import json
from pathlib import Path

import pytest

from melian.core.bus import EventBus, persist_bus, restore_all, rotate_bus, restore_bus


class TestRotation:
    def test_a_small_bus_does_not_rotate(self, tmp_path: Path):
        bus = EventBus()
        bus.emit("e.1", contract_id="C", agent_id="ag")
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        segments = rotate_bus(path, max_bytes=100_000)
        assert segments == [path]  # sin rotacion necesaria

    def test_rotates_when_exceeding_the_size(self, tmp_path: Path):
        """The large bus is cut into ordered segments."""
        bus = EventBus()
        for i in range(50):
            bus.emit("e.evento", contract_id="C", agent_id="ag",
                     payload={"i": i, "x": "y" * 60})
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        assert path.stat().st_size > 1000
        segments = rotate_bus(path, max_bytes=900)
        assert len(segments) >= 2
        # all segments exist and are numbered .jsonl files
        for s in segments:
            assert s.suffix == ".jsonl"
            assert s.exists()

    def test_restoring_segments_equivalent_to_flat(self, tmp_path: Path):
        """A segmented bus restores IDENTICALLY to a
        flat one — rotation is transparent to the reader."""
        bus = EventBus()
        for i in range(30):
            bus.emit("e.evento", contract_id="C", agent_id="ag",
                     payload={"i": i, "x": "y" * 80})
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        total_plano = len(restore_bus(path).history_for("C"))

        segments = rotate_bus(path, max_bytes=900)
        r = restore_bus(segments[0] if len(segments) == 1 else segments[0])
        # restore over the active segment (the last one) + the previous:
        # the rotation API returns ALL segments and the
        # directory restore joins them
        total_segmentado = len(restore_all(segments).history_for("C"))
        assert total_segmentado == total_plano

    def test_the_active_segment_keeps_receiving_events(self, tmp_path: Path):
        """After rotating, appends continue in the active segment and
        the full history (all segments) checks out."""
        bus = EventBus()
        for i in range(30):
            bus.emit("e.a", contract_id="C", agent_id="ag",
                     payload={"x": "y" * 80})
        path = persist_bus(bus, tmp_path / "bus.jsonl")
        segments = rotate_bus(path, max_bytes=900)
        activo = segments[-1]
        # new events go to the active segment (the daemon persists there)
        bus2 = restore_all(segments)
        bus2.emit("e.nuevo", contract_id="C", agent_id="ag")
        persist_bus(bus2, activo)
        r = restore_all(segments)
        tipos = [e.type_ for e in r.history_for("C")]
        assert "e.nuevo" in tipos
        assert tipos.count("e.a") == 30  # nada se perdio
