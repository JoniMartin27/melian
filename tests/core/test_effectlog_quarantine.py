"""Tests for in-doubt quarantine and replay.

Reviewer finding (): (1) FLAG raising in the guard
on every boot = crash-loop; (2) surfacing must derive from the log
with idempotent replay, not from the moment of the crash; (3) intents
after an in-doubt do not depend on it.
"""
from pathlib import Path

import pytest

from melian.core.signals import EffectLog, InDoubtSignal, SignalInbox


class TestQuarantine:
    def test_in_doubts_is_a_readable_list(self, tmp_path: Path):
        """No throw: boot asks and gets the list."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")
        log.record_intent("sig-b")
        log.confirm_applied("sig-c")
        assert sorted(log.in_doubts()) == ["sig-a", "sig-b"]

    def test_quarantine_parks_without_throwing(self, tmp_path: Path):
        """Boot quarantines the in-doubt: the guard no longer raises
        (no crash-loop), returns False (do not apply) until resolution."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")
        log.quarantine("sig-a")
        assert log.guard("sig-a") is False  # aparcado, sin excepcion
        assert log.status("sig-a") == "quarantined"

    def test_resolving_the_quarantine_on_both_sides(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")
        log.quarantine("sig-a")
        # a human (or the contract) decides: it HAD been applied
        log.resolve("sig-a", applied=True)
        assert log.already_applied("sig-a")
        # ...or it had NOT been applied
        log.record_intent("sig-b")
        log.quarantine("sig-b")
        log.resolve("sig-b", applied=False)
        assert log.guard("sig-b") is True  # re-aplicable
        assert log.status("sig-b") == "none"

    def test_persistent_quarantine(self, tmp_path: Path):
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")
        log.quarantine("sig-a")
        log2 = EffectLog(tmp_path / "effects.jsonl")
        assert log2.status("sig-a") == "quarantined"
        assert log2.guard("sig-a") is False

    def test_flag_keeps_raising_without_quarantine(self, tmp_path: Path):
        """The default FLAG policy remains for the direct consumer
        that has NOT quarantined yet."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")
        with pytest.raises(InDoubtSignal):
            log.guard("sig-a")


class TestCausality:
    def test_subsequent_intents_are_independent(self, tmp_path: Path):
        """An in-doubt does not pollute later signals: B is
        applied and confirmed even though A is still in-doubt."""
        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")   # queda in-doubt
        log.record_intent("sig-b")
        log.confirm_applied("sig-b")
        assert log.already_applied("sig-b")
        assert "sig-a" in log.in_doubts()
        # resolving A later does not touch B
        log.resolve("sig-a", applied=False)
        assert log.already_applied("sig-b")


class TestReplayIdempotency:
    def test_replay_emits_once_per_signal(self, tmp_path: Path):
        """Boot would re-emit the in-doubts to the bus; the replay is
        idempotent: the same signal is not emitted twice."""
        from melian.adapters.pipeline import ProviderPipeline
        from melian.adapters.providers.stub import StubProvider
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor

        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-fantasma")

        bus = EventBus()
        executor = ContractExecutor(
            pipeline=ProviderPipeline(StubProvider(scripted_responses=["ok"])),
            bus=bus, effect_log=log)
        executor.replay_in_doubts("C-1")
        executor.replay_in_doubts("C-1")  # segundo boot: nada nuevo
        eventos = [e for e in bus.history_for("C-1")
                   if e.type_ == "human.signal.in_doubt"]
        ids = [e.payload["signal_id"] for e in eventos]
        assert ids == ["sig-fantasma"]

    def test_replay_without_in_doubts_emits_nothing(self, tmp_path: Path):
        from melian.adapters.pipeline import ProviderPipeline
        from melian.adapters.providers.stub import StubProvider
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor

        log = EffectLog(tmp_path / "effects.jsonl")
        bus = EventBus()
        executor = ContractExecutor(
            pipeline=ProviderPipeline(StubProvider(scripted_responses=["ok"])),
            bus=bus, effect_log=log)
        executor.replay_in_doubts("C-1")
        assert len(bus.history_for("C-1")) == 0


class TestReplayRevalidation:
    def test_replay_does_not_emit_what_was_resolved_during_the_snapshot(self, tmp_path: Path):
        """Replay<->resolve race: the in_doubts() snapshot went
        stale (the signal was quarantined by another process); the
        replay revalidates and does not emit it."""
        from melian.adapters.pipeline import ProviderPipeline
        from melian.adapters.providers.stub import StubProvider
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor

        log = EffectLog(tmp_path / "effects.jsonl")
        log.record_intent("sig-a")
        log.quarantine("sig-a")  # resolved by "another process"

        # the snapshot lies: it returns sig-a even though it is no longer an intent
        log.in_doubts = lambda: ["sig-a"]

        bus = EventBus()
        executor = ContractExecutor(
            pipeline=ProviderPipeline(StubProvider(scripted_responses=["ok"])),
            bus=bus, effect_log=log)
        executor.replay_in_doubts("C-1")
        eventos = [e for e in bus.history_for("C-1")
                   if e.type_ == "human.signal.in_doubt"]
        assert eventos == []  # revalidado: no se emite
