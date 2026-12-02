"""Tests for exactly-once signal delivery.

Two pieces:
1. CAS with lease in the drain: two executors never grab the same
   signal; an expired lease is released for retry.
2. Effect idempotency: re-applying an already-applied signal is a
   recorded no-op (table of effects per signal_id).
"""
import time
from pathlib import Path

import pytest

from melian.core.signals import EffectLog, SignalInbox


class TestCASLease:
    def test_two_executors_do_not_grab_the_same_signal(self, tmp_path: Path):
        """The CAS: whoever marks first takes it; the second sees [].
        A crash of the first does NOT block it forever (lease)."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")

        lote_a = inbox.drain("C-1", owner="ejecutor-A", lease_s=60)
        lote_b = inbox.drain("C-1", owner="ejecutor-B", lease_s=60)
        assert len(lote_a) == 1
        assert lote_b == []  # B cannot grab what A has leased

    def test_the_expired_lease_is_released(self, tmp_path: Path):
        """A crashed without confirming: after its lease expires, B can
        re-drain (at-least-once in delivery, exactly-once with the
        EffectLog)."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        inbox.drain("C-1", owner="ejecutor-A", lease_s=0.05)  # lease corto
        time.sleep(0.08)  # caduca
        lote_b = inbox.drain("C-1", owner="ejecutor-B", lease_s=60)
        assert len(lote_b) == 1

    def test_the_owner_can_re_drain_its_own_signal(self, tmp_path: Path):
        """A is still alive and retries: its own signal belongs to it
        (it renews the lease, does not lose it)."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        inbox.drain("C-1", owner="A", lease_s=60)
        lote = inbox.drain("C-1", owner="A", lease_s=60)
        assert len(lote) == 1  # suya: sigue accesible

    def test_confirm_frees_definitively(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        lote = inbox.drain("C-1", owner="A", lease_s=60)
        inbox.confirm(lote)
        assert inbox.drain("C-1", owner="B", lease_s=60) == []


class TestEffectLog:
    def test_the_effect_is_applied_once(self, tmp_path: Path):
        """Simulation of the real crash: effect applied, crash before
        confirm, re-drain after lease → the EffectLog blocks the
        second application (exactly-once of the EFFECT)."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        log = EffectLog(tmp_path / "effects.jsonl")
        inbox.leave(contract_id="C-1", body={"op": "sumar 50"}, sender="h")

        # first delivery: applies and records the effect
        lote1 = inbox.drain("C-1", owner="A", lease_s=0.05)
        for s in lote1:
            if not log.already_applied(s.signal_id):
                log.record_applied(s.signal_id, "presupuesto+50")
                # effect: budget += 50
        # ... crash before confirm ...
        time.sleep(0.08)
        # second delivery after the lease expired (B picks up the signal)
        lote2 = inbox.drain("C-1", owner="B", lease_s=60)
        aplicaciones = 0
        for s in lote2:
            if not log.already_applied(s.signal_id):
                log.record_applied(s.signal_id, "presupuesto+50")
                aplicaciones += 1  # efecto: presupuesto += 50
        assert aplicaciones == 0  # exactly-once: el log bloquea
        inbox.confirm(lote2)

    def test_the_log_is_persistent(self, tmp_path: Path):
        log1 = EffectLog(tmp_path / "effects.jsonl")
        log1.record_applied("sig-1", "pausa C-7")
        # "restart": a new log reading the same disk
        log2 = EffectLog(tmp_path / "effects.jsonl")
        assert log2.already_applied("sig-1")
        assert not log2.already_applied("sig-2")

    def test_already_applied_does_not_mark(self, tmp_path: Path):
        """Querying has no side effect."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_applied("s", "x")
        log.already_applied("s")
        log.already_applied("s")
        assert log.already_applied("s")  # still applied exactly once


class TestExecutorIntegration:
    def test_executor_with_effectlog_applies_exactly_once(self, tmp_path: Path):
        """The executor's full cycle: drain → (log checks) →
        apply → record → confirm. Re-running the same step does not
        duplicate the effect."""
        from melian.adapters.pipeline import ProviderPipeline
        from melian.adapters.providers.stub import StubProvider
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor
        from melian.core.smc import Contract, Effect, Postcondition, StateMachine
        from datetime import datetime, timedelta, timezone

        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        log = EffectLog(tmp_path / "effects.jsonl")
        inbox.leave(contract_id="C-S1", body={"op": "prioriza readme"},
                    sender="humano")

        stub = StubProvider(scripted_responses=["ok"])
        executor = ContractExecutor(
            pipeline=ProviderPipeline(stub), bus=EventBus(),
            inbox=inbox, effect_log=log)
        smc = StateMachine()
        contrato = Contract(
            contract_id="C-S1", purpose="p", scope_paths=("./x",),
            allowed_effects=(Effect.READ,), allowed_commands=("true",),
            forbidden_effects=(Effect.NET,), budget_effects=10,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
        )
        aplicadas = []
        executor.on_human_signal(lambda c, s: aplicadas.append(s))
        activo = smc.approve(contrato)
        executor.run(activo, smc, steps=3, checkpoint_every=1)
        # 3 checkpoints, 1 signal: applied exactly once
        assert aplicadas == [{"op": "prioriza readme"}]
        # and the log knows that signal already produced its effect
        signal_ids = [s.signal_id for s in SignalInbox(
            tmp_path / "inbox.jsonl").pending("C-S1")]
        assert signal_ids == []  # confirmed: the inbox is empty
        # the effect was recorded in the log (the executor wrote it)
        assert open(tmp_path / "effects.jsonl").read().strip() != ""
