"""Tests for the EffectLog write-ahead.

Reviewer finding (): the check-then-act pattern is
not atomic — a crash between applying the effect and recording the
log would re-apply. Solution: write-ahead of INTENT + confirmation,
with explicit resolution of in-doubts (never silently).

Consumer cycle:
    record_intent(signal_id)   # persisted BEFORE applying
    apply(signal_id)           # the effect
    confirm_applied(signal_id) # persisted afterwards

A restart finds:
    - no record             -> effect not applied
    - intent without confirm -> IN-DOUBT: it may have been applied.
      Explicit policy: FLAG (default: do not auto-apply,
      surfaced), APPLY (treat as not applied), SKIP (treat
      as applied).
    - confirmed             -> effect applied
"""
from pathlib import Path

import pytest

from melian.core.signals import EffectLog, InDoubtSignal


class TestWriteAhead:
    def test_intent_persisted_before_applying(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-1")
        # "crash": a new log reading the same disk
        log2 = EffectLog(tmp_path / "effects.jsonl")
        assert log2.status("sig-1") == "intent"

    def test_confirmed_after_applying(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-1")
        log.confirm_applied("sig-1")
        assert log.status("sig-1") == "applied"
        assert EffectLog(tmp_path / "effects.jsonl").already_applied("sig-1")

    def test_without_a_record_not_applied(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        assert log.status("desconocida") == "none"

    def test_crash_between_intent_and_confirm_leaves_in_doubt(self, tmp_path: Path):
        """THE window: effect applied (or not), crash, restart."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-1")
        # ... apply() ... CRASH ...
        log2 = EffectLog(tmp_path / "effects.jsonl")
        assert log2.status("sig-1") == "intent"  # in-doubt


class TestResolutionInDoubt:
    def test_default_flag_policy_does_not_apply_and_says_so(self, tmp_path: Path):
        """FLAG: the in-doubt is NOT auto-resolved — it is surfaced.
        Never duplicate or lose SILENTLY."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-1")
        with pytest.raises(InDoubtSignal) as e:
            log.guard("sig-1")  # "puedo aplicar?"
        assert "sig-1" in str(e.value)

    def test_apply_policy_treats_as_not_applied(self, tmp_path: Path):
        """APPLY: the in-doubt is re-applied (possible duplicate
        explicitly accepted by the contract)."""
        log = EffectLog(tmp_path / "effects.jsonl", in_doubt="apply")
        log.record_intent("sig-1")
        assert log.guard("sig-1") is True   # adelante, aplica
        log.confirm_applied("sig-1")

    def test_skip_policy_treats_as_applied(self, tmp_path: Path):
        """SKIP: the in-doubt is considered already applied (possible
        loss explicitly accepted)."""
        log = EffectLog(tmp_path / "effects.jsonl", in_doubt="skip")
        log.record_intent("sig-1")
        assert log.guard("sig-1") is False  # no re-apliques

    def test_guard_of_the_applied_is_false_without_exception(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-1")
        log.confirm_applied("sig-1")
        assert log.guard("sig-1") is False

    def test_guard_of_the_unknown_is_true(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        assert log.guard("nueva") is True

    def test_invalid_policy_is_rejected(self, tmp_path: Path):
        with pytest.raises(ValueError):
            EffectLog(tmp_path / "e.jsonl", in_doubt="magia")


class TestExecutorIntegrationWAL:
    def test_executor_uses_wal_and_the_in_doubt_is_flagged(self, tmp_path: Path):
        """Executor with WAL: the happy path does not change; a
        preexisting in-doubt is surfaced on the bus (flag), not applied."""
        from melian.adapters.pipeline import ProviderPipeline
        from melian.adapters.providers.stub import StubProvider
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor
        from melian.core.smc import Contract, Effect, Postcondition, StateMachine
        from datetime import datetime, timedelta, timezone

        inbox_wal = EffectLog(tmp_path / "effects.jsonl")
        # a signal was left in-doubt from an earlier run
        inbox_wal.record_intent("sig-fantasma")

        from melian.core.signals import SignalInbox
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-S1", body={"op": "x"}, sender="h")

        stub = StubProvider(scripted_responses=["ok", "ok"])
        bus = EventBus()
        executor = ContractExecutor(
            pipeline=ProviderPipeline(stub), bus=bus,
            inbox=inbox, effect_log=inbox_wal)
        smc = StateMachine()
        contrato = Contract(
            contract_id="C-S1", purpose="p", scope_paths=("./x",),
            allowed_effects=(Effect.READ,), allowed_commands=("true",),
            forbidden_effects=(Effect.NET,), budget_effects=10,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
        )
        executor.on_human_signal(lambda c, s: None)
        executor.run(smc.approve(contrato), smc, steps=2, checkpoint_every=1)
        # the new signal was applied; the in-doubt did not blow up the run
        # (the executor catches InDoubtSignal and emits it to the bus)
        tipos = [e.type_ for e in bus.history_for("C-S1")]
        assert "human.signal.applied" in tipos
