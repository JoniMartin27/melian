"""Tests for the Watchtower.

Periodic observer that consumes the bus, detects drift and acts.
"""
from datetime import datetime, timedelta, timezone

import pytest

from melian.core.bus import Event, EventBus
from melian.observers.watchtower import Watchtower, WatchtowerAction


def ts(minutes_ago: float = 0.0) -> float:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).timestamp()


class TestDriftDetection:
    def test_infinite_loop_detected(self):
        """The same event type and payload repeated N times = loop."""
        bus = EventBus()
        wt = Watchtower(bus)
        for i in range(12):
            bus.emit(
                "step.attempted", contract_id="C-1", agent_id="ag-1",
                payload={"action": "misma accion", "result": "fallo"},
            )
        findings = wt.scan()
        assert any(f.kind == "loop" for f in findings)

    def test_spend_without_progress_detected(self):
        """Many attempts WITH varied cost and no checkpoint: it is not
        a mechanical loop (each attempt differs) but it makes no progress."""
        bus = EventBus()
        wt = Watchtower(bus)
        for i in range(10):
            bus.emit(
                "step.attempted", contract_id="C-1", agent_id="ag-1",
                payload={"cost": 1.0, "attempt": i},
            )
        # no checkpoint.reached for C-1
        findings = wt.scan()
        assert any(f.kind == "spend_no_progress" for f in findings)
        # and it is NOT a loop: the attempts differ
        assert not any(f.kind == "loop" for f in findings)

    def test_stalled_contract_detected(self):
        """No recent events in an Active contract."""
        bus = EventBus()
        wt = Watchtower(bus)
        # an event 3 hours ago, nothing since
        e = bus.emit("contract.started", contract_id="C-1", agent_id="ag-1")
        # rewrite the history timestamp to 3h ago
        bus._history[-1] = Event(
            type_=e.type_, contract_id=e.contract_id, agent_id=e.agent_id,
            payload=e.payload, timestamp=ts(180), sequence=e.sequence, event_id=e.event_id,
        )
        findings = wt.scan(stale_after_minutes=60)
        assert any(f.kind == "stalled" for f in findings)

    def test_healthy_execution_without_findings(self):
        bus = EventBus()
        wt = Watchtower(bus)
        for step in range(1, 5):
            bus.emit("step.attempted", contract_id="C-1", agent_id="ag-1",
                     payload={"action": f"paso {step}", "cost": 1.0})
            bus.emit("checkpoint.reached", contract_id="C-1", agent_id="ag-1",
                     payload={"step": step})
        assert wt.scan() == []

    def test_findings_carry_attribution(self):
        """every finding names contract and agent."""
        bus = EventBus()
        wt = Watchtower(bus)
        for _ in range(12):
            bus.emit("step.attempted", contract_id="C-7", agent_id="ag-9",
                     payload={"action": "x"})
        f = [x for x in wt.scan() if x.kind == "loop"][0]
        assert f.contract_id == "C-7"
        assert f.agent_id == "ag-9"


class TestActions:
    def test_the_default_action_for_a_loop_is_halt(self):
        bus = EventBus()
        actions = []
        wt = Watchtower(bus, on_action=actions.append)
        for _ in range(12):
            bus.emit("step.attempted", contract_id="C-1", agent_id="ag-1",
                     payload={"action": "x"})
        wt.enforce(wt.scan())
        assert len(actions) == 1
        assert actions[0].action is WatchtowerAction.HALT

    def test_spend_without_progress_fires_replan(self):
        bus = EventBus()
        actions = []
        wt = Watchtower(bus, on_action=actions.append)
        for i in range(10):
            bus.emit("step.attempted", contract_id="C-1", agent_id="ag-1",
                     payload={"cost": 1.0, "attempt": i})
        wt.enforce(wt.scan())
        assert any(v.action is WatchtowerAction.REPLAN for v in actions)

    def test_stalling_notifies_the_human(self):
        bus = EventBus()
        actions = []
        wt = Watchtower(bus, on_action=actions.append)
        e = bus.emit("contract.started", contract_id="C-1", agent_id="ag-1")
        bus._history[-1] = Event(
            type_=e.type_, contract_id=e.contract_id, agent_id=e.agent_id,
            payload=e.payload, timestamp=ts(180), sequence=e.sequence, event_id=e.event_id,
        )
        wt.enforce(wt.scan(stale_after_minutes=60))
        assert actions[0].action is WatchtowerAction.NOTIFY_HUMAN

    def test_actions_are_published_on_the_bus(self):
        """The Watchtower acts through the bus, not outside it."""
        bus = EventBus()
        recibidas = []
        bus.subscribe("watchtower.*", lambda e: recibidas.append(e))
        wt = Watchtower(bus)
        for _ in range(12):
            bus.emit("step.attempted", contract_id="C-1", agent_id="ag-1",
                     payload={"action": "x"})
        wt.enforce(wt.scan())
        assert recibidas
        assert all(e.type_.startswith("watchtower.") for e in recibidas)


class TestHistory:
    def test_queries_historical_cost_of_a_pattern(self):
        """HA-3: the audit consults history, not just the present."""
        bus = EventBus()
        wt = Watchtower(bus)
        # yesterday: the same loop pattern in C-9
        for _ in range(12):
            e = bus.emit("step.attempted", contract_id="C-9", agent_id="ag-2",
                         payload={"action": "x", "cost": 2.0})
            bus._history[-1] = Event(
                type_=e.type_, contract_id=e.contract_id, agent_id=e.agent_id,
                payload=e.payload, timestamp=ts(60 * 24), sequence=e.sequence, event_id=e.event_id,
            )
        coste = wt.historical_cost_of_loops()
        assert coste > 0
