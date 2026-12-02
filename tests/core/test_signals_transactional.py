"""Tests for the transactional SignalInbox drain.

Reviewer finding (): a non-transactional drain
duplicates or loses signals if the process dies at the exact wrong
moment. Solution: two-phase confirmation — draining marks as
IN_PROGRESS (flushed to disk), the consumer confirms, and the state
persists the offset. A mid-way crash re-drains what was not
confirmed (exactly-once per signal_id within the process,
at-least-once across a crash, without duplicating in the
consumer's hands thanks to dedup by signal_id).
"""
from pathlib import Path

import pytest

from melian.core.signals import SignalInbox


class TestTransactionalDrain:
    def test_drain_and_confirm_normal_flow(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        lote = inbox.drain("C-1")
        assert len(lote) == 1
        inbox.confirm(lote)  # ack del consumidor
        # the file no longer has the signal
        assert inbox.pending("C-1") == []

    def test_crash_before_confirm_re_drains_without_duplicating(self, tmp_path: Path):
        """The consumer died after receiving the batch but before
        confirming: a NEW consumer re-drains; whichever consumer
        survives deduplicates by signal_id."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        lote1 = inbox.drain("C-1")          # recibido, NO confirmado
        # "crash": a new inbox reading the same disk
        inbox2 = SignalInbox(tmp_path / "inbox.jsonl")
        lote2 = inbox2.drain("C-1")
        # re-drain: the signal is still available (at-least-once)...
        assert len(lote2) == 1
        # ...with the SAME identity: dedup in the consumer is trivial
        assert lote2[0].signal_id == lote1[0].signal_id
        inbox2.confirm(lote2)
        assert SignalInbox(tmp_path / "inbox.jsonl").pending("C-1") == []

    def test_confirming_twice_is_idempotent(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        lote = inbox.drain("C-1")
        inbox.confirm(lote)
        inbox.confirm(lote)  # ack duplicado: sin error, sin efecto
        assert inbox.pending("C-1") == []

    def test_signals_of_another_contract_are_not_touched(self, tmp_path: Path):
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"a": 1}, sender="h")
        inbox.leave(contract_id="C-2", body={"b": 2}, sender="h")
        lote = inbox.drain("C-1")
        inbox.confirm(lote)
        assert len(inbox.pending("C-2")) == 1  # C-2 intacto

    def test_in_progress_state_survives_the_restart(self, tmp_path: Path):
        """The IN_PROGRESS state lives on disk, not in memory."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"n": 1}, sender="h")
        inbox.drain("C-1")  # sin confirmar
        inbox_fresco = SignalInbox(tmp_path / "inbox.jsonl")
        # the fresh inbox sees the signal as pending (re-drain)
        assert len(inbox_fresco.drain("C-1")) == 1

    def test_drain_mixes_pending_and_in_progress(self, tmp_path: Path):
        """New pending + old unconfirmed = both in the batch."""
        inbox = SignalInbox(tmp_path / "inbox.jsonl")
        inbox.leave(contract_id="C-1", body={"vieja": 1}, sender="h")
        inbox.drain("C-1")  # no confirmada
        inbox.leave(contract_id="C-1", body={"nueva": 2}, sender="h")
        lote = inbox.drain("C-1")
        cuerpos = sorted(s.body.get("vieja", s.body.get("nueva", 0)) for s in lote)
        assert len(lote) == 2
