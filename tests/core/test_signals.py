"""Tests for the persisted SignalInbox .

Any channel (Telegram, CLI, another agent) leaves signals on disk;
the executor drains them at checkpoints. A signal survives the
executor's restart — the channel is TRULY asynchronous.
"""
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.stub import StubProvider
from melian.core.bus import EventBus
from melian.core.executor import ContractExecutor
from melian.core.signals import SignalInbox
from melian.core.smc import Contract, ContractState, Effect, Postcondition, StateMachine


def make_contract() -> Contract:
    return Contract(
        contract_id="C-S1",
        purpose="prueba de senales",
        scope_paths=("./x",),
        allowed_effects=(Effect.READ, Effect.WRITE),
        allowed_commands=("true",),
        forbidden_effects=(Effect.NET,),
        budget_effects=50,
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
    )


class TestSignalInbox:
    def test_leave_and_drain(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-S1", body={"orden": "prioriza X"}, sender="telegram")
        pendientes = inbox.drain("C-S1")
        assert len(pendientes) == 1
        assert pendientes[0].body == {"orden": "prioriza X"}
        assert pendientes[0].signal_id
        # empty confirmation (transactional drain)
        inbox.confirm(pendientes)
        assert inbox.drain("C-S1") == []

    def test_signals_survive_the_restart(self, tmp_path: Path):
        """The key point: another process (another inbox over the same
        file) sees the signals left by the first one."""
        inbox_a = SignalInbox(tmp_path / "inbox.jsonl")
        inbox_a.leave(contract_id="C-S1", body={"nota": "desde telegram"},
                      sender="humano")
        # "restart": a new instance reading the same disk
        inbox_b = SignalInbox(tmp_path / "inbox.jsonl")
        pendientes = inbox_b.drain("C-S1")
        assert pendientes[0].body == {"nota": "desde telegram"}

    def test_isolated_per_contract(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"a": 1}, sender="x")
        inbox.leave(contract_id="C-2", body={"b": 2}, sender="x")
        assert len(inbox.drain("C-1")) == 1
        assert len(inbox.drain("C-2")) == 1


class TestExecutorWithInbox:
    def test_external_signal_applied_at_checkpoint(self, tmp_path: Path):
        """Full flow: a channel leaves a signal BEFORE startup; the
        executor applies it at its checkpoint and keeps going without blocking."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-S1", body={"orden": "cambia el enfoque"},
                    sender="telegram-humano")

        stub = StubProvider(scripted_responses=["ok"])
        executor = ContractExecutor(
            pipeline=ProviderPipeline(stub), bus=EventBus(), inbox=inbox)
        smc = StateMachine()
        activo = smc.approve(make_contract())

        aplicadas = []
        executor.on_human_signal(lambda c, s: aplicadas.append(s))
        executor.run(activo, smc, steps=2, checkpoint_every=1)

        assert aplicadas == [{"orden": "cambia el enfoque"}]
        assert len(stub.calls) == 2  # no se bloqueo ni perdio pasos

    def test_signal_leaves_a_lease_on_the_bus(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        stub = StubProvider(scripted_responses=["ok"])
        bus = EventBus()
        executor = ContractExecutor(
            pipeline=ProviderPipeline(stub), bus=bus, inbox=inbox)
        smc = StateMachine()
        activo = smc.approve(make_contract())

        executor.enqueue_signal("C-S1", {"orden": "revisa el readme"},
                                sender="humano")
        executor.run(activo, smc, steps=1, checkpoint_every=1)

        tipos = [e.type_ for e in bus.history_for("C-S1")]
        assert "human.signal.queued" in tipos
        assert "human.signal.applied" in tipos

    def test_the_inbox_still_exists_without_memory(self, tmp_path: Path):
        """Signal on disk + a NEW executor (no in-memory state):
        the drain works the same — real persistence."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-S1", body={"orden": "tardia"},
                    sender="humano")
        time.sleep(0.01)

        stub = StubProvider(scripted_responses=["ok"])
        executor = ContractExecutor(  # ejecutor fresco, solo inbox
            pipeline=ProviderPipeline(stub), bus=EventBus(), inbox=inbox)
        smc = StateMachine()
        activo = smc.approve(make_contract())
        aplicadas = []
        executor.on_human_signal(lambda c, s: aplicadas.append(s))
        executor.run(activo, smc, steps=1, checkpoint_every=1)
        assert aplicadas == [{"orden": "tardia"}]
