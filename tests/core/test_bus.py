"""Tests for the core event bus.
"""
import pytest

from melian.core.bus import Event, EventBus, subscribe, publish


class TestEvent:
    def test_event_carries_contract_id_and_agent_id(self):
        e = Event(type_="contract.started", contract_id="C-1", agent_id="ag-1", payload={"x": 1})
        assert e.contract_id == "C-1"
        assert e.agent_id == "ag-1"

    def test_event_carries_timestamp_and_sequence(self):
        bus = EventBus()
        e1 = bus.emit("e.a", contract_id="C-1", agent_id="ag-1")
        e2 = bus.emit("e.b", contract_id="C-1", agent_id="ag-1")
        assert e2.sequence > e1.sequence
        assert e1.timestamp <= e2.timestamp

    def test_correlation_by_contract_id(self):
        bus = EventBus()
        bus.emit("e.a", contract_id="C-1", agent_id="ag")
        bus.emit("e.b", contract_id="C-2", agent_id="ag")
        bus.emit("e.c", contract_id="C-1", agent_id="ag")
        hist = bus.history_for("C-1")
        assert [e.type_ for e in hist] == ["e.a", "e.c"]


class TestEventBus:
    def test_publish_notifies_the_subscribers_of_the_type(self):
        bus = EventBus()
        recibido = []
        subscribe(bus, "contract.*", recibido.append)
        publish(bus, Event(type_="contract.started", contract_id="C-1", agent_id="ag"))
        publish(bus, Event(type_="otro.tipo", contract_id="C-1", agent_id="ag"))
        assert len(recibido) == 1
        assert recibido[0].type_ == "contract.started"

    def test_two_level_wildcard(self):
        bus = EventBus()
        recibido = []
        subscribe(bus, "contract.paused", recibido.append)
        publish(bus, Event(type_="contract.paused", contract_id="C-1", agent_id="ag"))
        assert len(recibido) == 1

    def test_several_subscribers_receive_everything(self):
        bus = EventBus()
        a, b = [], []
        subscribe(bus, "x.*", a.append)
        subscribe(bus, "x.y", b.append)
        publish(bus, Event(type_="x.y", contract_id="C-1", agent_id="ag"))
        assert len(a) == 1 and len(b) == 1

    def test_emit_publishes_and_returns_the_event(self):
        bus = EventBus()
        recibido = []
        subscribe(bus, "e.*", recibido.append)
        e = bus.emit("e.x", contract_id="C-1", agent_id="ag-1", payload={"k": "v"})
        assert recibido[0] is e
        assert e.payload == {"k": "v"}


class TestOTelExport:
    """OL-1: the bus must be exportable as spans."""

    def test_export_as_otel_like_dictionaries(self):
        bus = EventBus()
        bus.emit("contract.started", contract_id="C-1", agent_id="ag-1", payload={"p": 1})
        bus.emit("checkpoint.reached", contract_id="C-1", agent_id="ag-1")
        spans = bus.export_spans()
        assert len(spans) == 2
        s = spans[0]
        # standard attributes an OTel consumer expects
        assert s["name"] == "contract.started"
        assert s["attributes"]["contract_id"] == "C-1"
        assert s["attributes"]["agent_id"] == "ag-1"
        assert "timestamp" in s
