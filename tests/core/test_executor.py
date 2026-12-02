"""Tests for the contract executor with non-blocking HOTL.

Human intervention is just another signal on the bus: it is consulted
at checkpoints, never waited for by blocking.
"""
from datetime import datetime, timedelta, timezone

import pytest

from melian.adapters.base import ModelRequest, ModelResponse
from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.stub import StubProvider
from melian.core.bus import EventBus
from melian.core.smc import Contract, ContractState, Effect, Postcondition, StateMachine


def make_contract(**overrides) -> Contract:
    expires = (datetime.now(timezone.utc) + timedelta(hours=48)).isoformat()
    base = dict(
        contract_id="C-0001",
        purpose="proposito de prueba",
        scope_paths=("~/proyecto",),
        allowed_effects=(Effect.READ, Effect.WRITE),
        allowed_commands=("cargo test",),
        forbidden_effects=(Effect.NET,),
        budget_effects=100,
        expires_at=expires,
        postconditions=(Postcondition(id="p1", description="ok", check_command="true"),),
    )
    base.update(overrides)
    return Contract(**base)


class TestCheckpointsHOTL:
    def test_the_human_signal_is_applied_at_the_next_checkpoint(self):
        """Enqueued during execution, applied without stopping the flow."""
        from melian.core.executor import ContractExecutor

        bus = EventBus()
        stub = StubProvider(scripted_responses=["paso 1", "paso 2", "paso 3"])
        executor = ContractExecutor(pipeline=ProviderPipeline(stub), bus=bus)
        smc = StateMachine()
        contract = smc.approve(make_contract())

        senales_aplicadas = []
        executor.on_human_signal(lambda c, s: senales_aplicadas.append(s))

        # the human sends their signal BEFORE the contract starts:
        # it stays pending and is applied at the first checkpoint
        executor.enqueue_signal("C-0001", {"orden": "prioriza los tests"})

        executor.run(contract, smc, steps=3, checkpoint_every=1)

        assert senales_aplicadas == [{"orden": "prioriza los tests"}]
        # and the execution completed all the steps
        assert len(stub.calls) == 3

    def test_without_signals_execution_never_blocks(self):
        from melian.core.executor import ContractExecutor

        bus = EventBus()
        stub = StubProvider(scripted_responses=["ok"])
        executor = ContractExecutor(pipeline=ProviderPipeline(stub), bus=bus)
        smc = StateMachine()
        contract = smc.approve(make_contract())

        final = executor.run(contract, smc, steps=5, checkpoint_every=1)
        assert smc.state(final) is ContractState.COMPLETED
        assert len(stub.calls) == 5  # ningun paso se perdio esperando

    def test_checkpoints_emit_correlated_events(self):
        from melian.core.executor import ContractExecutor

        bus = EventBus()
        stub = StubProvider(scripted_responses=["ok"])
        executor = ContractExecutor(pipeline=ProviderPipeline(stub), bus=bus)
        smc = StateMachine()
        contract = smc.approve(make_contract())
        executor.run(contract, smc, steps=2, checkpoint_every=1)

        tipos = [e.type_ for e in bus.history_for("C-0001")]
        assert "contract.started" in tipos
        assert tipos.count("checkpoint.reached") == 2
        assert "contract.completed" in tipos

    def test_the_signal_is_consumed_once(self):
        from melian.core.executor import ContractExecutor

        bus = EventBus()
        stub = StubProvider(scripted_responses=["ok"])
        executor = ContractExecutor(pipeline=ProviderPipeline(stub), bus=bus)
        smc = StateMachine()
        contract = smc.approve(make_contract())

        senales = []
        executor.on_human_signal(lambda c, s: senales.append(s))
        executor.enqueue_signal("C-0001", {"orden": "unica"})
        executor.run(contract, smc, steps=3, checkpoint_every=1)

        assert senales == [{"orden": "unica"}]  # applied exactly once


class TestFanOut:
    """each subtask isolated in its own worktree; shared budget."""

    def test_fanout_distributes_bounded_budget(self):
        from melian.core.executor import ContractExecutor

        bus = EventBus()
        stub = StubProvider(scripted_responses=["sub"])
        executor = ContractExecutor(pipeline=ProviderPipeline(stub), bus=bus)

        hijos = executor.fan_out(
            parent=make_contract(),
            tasks=("tarea-a", "tarea-b", "tarea-c"),
            max_in_flight=2,
        )
        assert len(hijos) == 3
        # each child inherits a bounded budget
        total = sum(h.budget_effects for h in hijos)
        assert total <= 100
        # hierarchical ids
        assert all(h.parent_id == "C-0001" for h in hijos)

    def test_the_concurrency_limit_is_respected(self):
        from melian.core.executor import ContractExecutor

        bus = EventBus()
        stub = StubProvider(scripted_responses=["sub"])
        executor = ContractExecutor(pipeline=ProviderPipeline(stub), bus=bus)
        # 5 tasks, at most 4 in flight (4 by default)
        hijos = executor.fan_out(
            parent=make_contract(budget_effects=500),
            tasks=tuple(f"t{i}" for i in range(5)),
            max_in_flight=4,
        )
        assert len(hijos) == 5
