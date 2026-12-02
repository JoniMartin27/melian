"""Tests for SubagentOrchestrator and RetryPool.

Dynamic spawn mid-cycle, inherited budget, depth limit, and
re-queueing with backoff of failed subcontracts.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from melian.core.bus import EventBus
from melian.core.orchestrator import (
    OrchestratorConfig,
    SubagentOrchestrator,
)
from melian.core.smc import Contract, ContractState, Effect, Postcondition, StateMachine


def make_contract(cid: str, budget: int = 100, state=None) -> Contract:
    c = _build(cid, budget)
    return StateMachine().approve(c)


def _build(cid: str, budget: int = 100) -> Contract:
    return Contract(
        contract_id=cid, purpose=f"proposito de {cid}",
        scope_paths=("./src",),
        allowed_effects=(Effect.READ, Effect.WRITE),
        allowed_commands=("true",),
        forbidden_effects=(Effect.PUBLISH,),
        budget_effects=budget,
        expires_at=(datetime.now(timezone.utc) +
                    timedelta(hours=2)).isoformat(),
        postconditions=(Postcondition(id="p", description="ok",
                                      check_command="true"),),
    )


class FakeWorker:
    """Subcontract executor: records and decides success."""

    def __init__(self, fail_first=0):
        self.calls = []
        self._fail_first = fail_first   # primeras N llamadas fallan

    def __call__(self, sub: Contract) -> str:
        self.calls.append(sub.contract_id)
        if len(self.calls) <= self._fail_first:
            raise RuntimeError("trabajo fallido simulado")
        return "hecho"


class TestDynamicSpawn:
    def test_spawn_mid_cycle(self):
        """The parent's executor raises a subcontract on the fly
        (not declared at startup) and it runs."""
        bus = EventBus()
        worker = FakeWorker()
        orch = SubagentOrchestrator(
            parent=make_contract("C-P"), bus=bus, worker=worker)
        resultado = orch.spawn(purpose="analiza X")
        assert resultado.ok is True
        assert len(worker.calls) == 1
        # the subcontract has an ID derived from the parent
        assert worker.calls[0].startswith("C-P.")

    def test_the_subcontract_inherits_and_stops_at_the_budget(self):
        """Inherited budget and RESERVE RELEASED: while a child
        runs, its reserve is out of the parent's reach; when it
        finishes (success or failure), the budget returns — a later
        sequential spawn can use it."""
        bus = EventBus()
        worker = FakeWorker()
        orch = SubagentOrchestrator(
            parent=make_contract("C-P", budget=100), bus=bus,
            worker=worker,
            config=OrchestratorConfig(spawn_budget=30))
        # 4 sequential spawns fit: each one releases when it finishes
        assert orch.spawn(purpose="t1").ok is True
        assert orch.spawn(purpose="t2").ok is True
        assert orch.spawn(purpose="t3").ok is True
        assert orch.spawn(purpose="t4").ok is True
        # but CONCURRENT ones do not fit: the reserve lives while the
        # child runs (a spy checking the available mid-run)
        disponibles = []
        def worker_spy(sub):
            disponibles.append(
                orch2._parent.budget_effects - orch2._spent)
            return "hecho"
        orch2 = SubagentOrchestrator(
            parent=make_contract("C-P2", budget=100), bus=bus,
            worker=worker_spy,
            config=OrchestratorConfig(spawn_budget=60))
        orch2.spawn(purpose="t1")
        assert disponibles == [40]   # 60 reservados DURANTE la corrida
        # the failed one also releases
        worker_fail = FakeWorker(fail_first=99)
        orch3 = SubagentOrchestrator(
            parent=make_contract("C-P3", budget=100), bus=bus,
            worker=worker_fail,
            config=OrchestratorConfig(spawn_budget=90,
                                      retry_max=1,
                                      retry_backoff_s=0.0))
        assert orch3.spawn(purpose="muere").ok is False
        assert orch3._spent == 0    # liberado tras el fallo
        assert orch3.spawn(purpose="otra").ok is False  # falla de trabajo, no de presupuesto
        assert "budget exhausted" not in orch3.spawn(purpose="x").detail

    def test_the_spawn_leaves_events_on_the_bus(self):
        bus = EventBus()
        orch = SubagentOrchestrator(
            parent=make_contract("C-P"), bus=bus, worker=FakeWorker())
        orch.spawn(purpose="t1")
        tipos = [e.type_ for e in bus._history]
        assert "subagent.spawned" in tipos
        assert "subagent.completed" in tipos

    def test_depth_limit_without_infinite_recursion(self):
        """A subcontract cannot spawn sub-subcontracts beyond
        max_depth: the recursion is cut."""
        bus = EventBus()
        # a worker that tries to spawn recursively
        class RecursiveWorker:
            def __init__(self):
                self.calls = []
            def __call__(self, sub: Contract):
                self.calls.append(sub.contract_id)
                # the child tries to spawn a grandchild
                orch = SubagentOrchestrator(
                    parent=sub, bus=bus, worker=self,
                    config=OrchestratorConfig(max_depth=1))
                try:
                    orch.spawn(purpose="nieto")
                except RuntimeError as e:
                    raise RuntimeError(
                        f"depth ok: {e}") from e
                return "hecho"
        worker = RecursiveWorker()
        orch = SubagentOrchestrator(
            parent=make_contract("C-P"), bus=bus, worker=worker,
            config=OrchestratorConfig(max_depth=1))
        resultado = orch.spawn(purpose="hijo")
        # the child ran; the grandchild was rejected by depth
        assert len(worker.calls) == 1

    def test_subcontract_failure_does_not_take_down_the_parent(self):
        bus = EventBus()
        worker = FakeWorker(fail_first=99)   # siempre falla
        orch = SubagentOrchestrator(
            parent=make_contract("C-P"), bus=bus, worker=worker)
        r1 = orch.spawn(purpose="explota")
        assert r1.ok is False
        assert "trabajo fallido" in r1.detail
        # the orchestrator stays operational
        tipos = [e.type_ for e in bus._history]
        assert "subagent.failed" in tipos


class TestRetryPool:
    def test_the_failed_subcontract_is_retried_until_success(self):
        """RetryPool: fails twice, the third time it goes. The
        success counts ONCE."""
        bus = EventBus()
        worker = FakeWorker(fail_first=2)
        orch = SubagentOrchestrator(
            parent=make_contract("C-P", budget=100), bus=bus,
            worker=worker,
            config=OrchestratorConfig(retry_max=3,
                                       retry_backoff_s=0.0))
        r = orch.spawn(purpose="con retries")
        assert r.ok is True
        assert len(worker.calls) == 3   # 2 fallos + 1 exito

    def test_exhausted_attempts_stay_failed(self):
        bus = EventBus()
        worker = FakeWorker(fail_first=99)
        orch = SubagentOrchestrator(
            parent=make_contract("C-P", budget=100), bus=bus,
            worker=worker,
            config=OrchestratorConfig(retry_max=2,
                                      retry_backoff_s=0.0))
        r = orch.spawn(purpose="imposible")
        assert r.ok is False
        # retry_max=2 RETRIES after the initial attempt: 3 runs
        assert len(worker.calls) == 3
        assert "retries exhausted" in r.detail

    def test_the_retry_is_audited_on_the_bus(self):
        bus = EventBus()
        worker = FakeWorker(fail_first=1)
        orch = SubagentOrchestrator(
            parent=make_contract("C-P"), bus=bus, worker=worker,
            config=OrchestratorConfig(retry_max=2,
                                      retry_backoff_s=0.0))
        orch.spawn(purpose="t")
        tipos = [e.type_ for e in bus._history]
        assert tipos.count("subagent.retry") == 1

    def test_retries_consume_budget(self):
        """No cheating: every retry costs; the pool respects the
        inherited budget."""
        bus = EventBus()
        worker = FakeWorker(fail_first=99)   # siempre falla
        orch = SubagentOrchestrator(
            parent=make_contract("C-P", budget=100), bus=bus,
            worker=worker,
            config=OrchestratorConfig(spawn_budget=10,
                                      retry_max=50,
                                      retry_backoff_s=0.0))
        orch.spawn(purpose="muere reintentando")
        # the budget only covered one full round of
        # retries (10 units), not 50
        assert len(worker.calls) <= 10
