"""SignalInbox: persistent human signals.

.. note::
   Component of **Melian** (open source standard). Closes the
   gap between "the human writes in their channel" and "the executor
   applies it at its checkpoint": signals live in a .jsonl
   file that any channel can write and the executor drains.

Typical use
----------
Any channel (Telegram bridge, CLI, another agent) leaves a
signal without knowing anything about the executor:

>>> from melian.core.signals import SignalInbox
>>> inbox = SignalInbox(".melian/inbox.jsonl")
>>> inbox.leave(contract_id="C-1", body={"order": "prioritize X"}, sender="human")

The executor configured with the same inbox drains its contract's
signals at each checkpoint, applies them without blocking (HOTL) and
confirms:

>>> batch = inbox.drain("C-1")      # marks EN_PROCESO and persists
>>> apply(batch)                 # the consumer does the work
>>> inbox.confirm(batch)            # definitive ack

Transactional semantics
-------------------------------
The drain is a **two-phase commit**:

1. ``drain`` marks the signals ``EN_PROCESO`` and persists BEFORE
   delivering the batch: the disk knows they are not confirmed.
2. ``confirm`` performs the ack and removes them; it is idempotent.

In the event of a crash between 1 and 2, a new consumer re-drains the
unconfirmed signals (**at-least-once**). Each signal keeps its stable
``signal_id``, so the consumer deduplicates trivially
(**exactly-once in the consumer's hands**). Signals from other
contracts are never touched.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from uuid import uuid4

from .executor import HumanSignal

#: states of a signal on disk
PENDING = "pending"
EN_PROCESO = "en_proceso"


class SignalInbox:
    """Persistent human signal queue with two-phase confirmation.

    Parameters
    ----------
    path
       Signals file (created on the first `leave`).
    """

    def __init__(self, path):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, dict] = {}   # signal_id -> record
        self._loaded = False

    def _load(self) -> None:
        """Lazy load from disk (an external channel may have written)."""
        if not self._loaded:
            if self._path.exists():
                for line in self._path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # corrupt line: discarded
                    self._cache[d["signal_id"]] = d
            self._loaded = True

    def _flush(self) -> None:
        with open(self._path, "w", encoding="utf-8") as f:
            for reg in self._cache.values():
                f.write(json.dumps(reg, ensure_ascii=False,
                                   separators=(",", ":")) + "\n")
            # fsync: without it, a machine crash loses signals held in
            # the page cache
            f.flush()
            os.fsync(f.fileno())
        self._loaded = True

    def _to_signal(self, reg: dict) -> HumanSignal:
        return HumanSignal(contract_id=reg["contract_id"],
                           body=dict(reg.get("body", {})),
                           signal_id=reg["signal_id"])

    # -- API ------------------------------------------------------------
    def leave(self, contract_id: str, body: dict,
              sender: str = "unknown") -> HumanSignal:
        """A channel leaves a signal for a contract (persisted)."""
        self._load()
        sig = HumanSignal(contract_id=contract_id, body=dict(body),
                          signal_id=uuid4().hex[:10])
        self._cache[sig.signal_id] = {
            "contract_id": contract_id,
            "body": sig.body,
            "signal_id": sig.signal_id,
            "state": PENDING,
        }
        self._flush()
        return sig

    def pending(self, contract_id: str) -> list[HumanSignal]:
        """Contract signals available to drain.

        Includes those marked EN_PROCESO but unconfirmed: after a crash,
        everything unconfirmed can be re-drained.
        """
        self._load()
        return [self._to_signal(reg) for reg in self._cache.values()
                if reg["contract_id"] == contract_id]

    def drain(self, contract_id: str, owner: str = "default",
              lease_s: float = 300.0) -> list[HumanSignal]:
        """CAS with lease: delivers signals by leasing them.

        A PENDING signal is leased to `owner` with a lease of
        `lease_s` seconds (persisted with a timestamp). Rules:

        - Another PENDING signal: gets leased (CAS).
        - Leased by ANOTHER owner with a LIVE lease: not delivered (its
          owner is working; do not take what belongs to someone else).
        - Leased by ANOTHER owner with an EXPIRED lease: released and
          leased to the new owner (the previous one crashed).
        - Leased by ME: renewed (retry by the same owner).

        Without an explicit owner, `default` keeps the basic semantics
        of the original tests (a single consumer).
        """
        self._load()
        now = time.time()
        lote = []
        for reg in self._cache.values():
            if reg["contract_id"] != contract_id:
                continue
            state = reg.get("state", PENDING)
            leased_by = reg.get("leased_by")
            leased_at = reg.get("leased_at", 0.0)
            # the lease is owned by the OWNER that requested it: its
            # validity is computed with the lease_s it was leased with
            leased_for = reg.get("leased_for", 0.0)
            lease_vivo = (time.time() - leased_at) < leased_for
            if state == PENDING:
                pass  # leasable
            elif leased_by != owner and lease_vivo:
                continue  # CAS failed: someone else's live ownership
            # elif: mine (renews) or someone else's expired lease (released)
            reg["state"] = EN_PROCESO
            reg["leased_by"] = owner
            reg["leased_at"] = now
            reg["leased_for"] = lease_s
            lote.append(self._to_signal(reg))
        if lote:
            self._flush()  # persist BEFORE delivering (two phases)
        return lote

    def confirm(self, lote: list[HumanSignal]) -> None:
        """Consumer's ack: the batch's signals disappear.

        Idempotent: confirming twice (or confirming what is already
        absent) does nothing. Signals outside the batch are not touched.
        """
        self._load()
        for s in lote:
            self._cache.pop(s.signal_id, None)  # absent = no-op
        self._flush()


class InDoubtSignal(Exception):
    """A signal was left in-doubt: recorded intent without confirmation.

    The effect MAY have been applied (crash between applying and
    confirming). The log never resolves it silently: the contract's
    policy (in_doubt=FLAG/APPLY/SKIP) decides.
    """


#: WAL states of an effect
W_NONE = "none"            # no record: effect not applied
W_INTENT = "intent"        # write-ahead: about to apply (in-doubt if it persists)
W_APPLIED = "applied"      # confirmed: effect applied
W_QUARANTINE = "quarantined"  # in-doubt parked awaiting resolution


class EffectLog:
    """Write-ahead log of effects, keyed by signal_id.

    Turns at-least-once into exactly-once OF THE EFFECT with
    WAL semantics:

    1. ``record_intent(signal_id)`` BEFORE applying (persisted).
    2. the consumer applies its effect.
    3. ``confirm_applied(signal_id)`` afterwards (persisted).

    A restart that finds an ``intent`` without a confirm has an
    IN-DOUBT: the effect may have been applied. Resolution
    belongs to the POLICY, never automatic or silent:

    - ``FLAG`` (default): ``guard`` raises InDoubtSignal — surfaced
      to the bus; neither duplicates nor loses without someone
      seeing it.
    - ``APPLY``: treat as not applied (possible duplicate
      accepted by the contract).
    - ``SKIP``: treat as applied (possible loss accepted).

    For HOTL signals the default is FLAG: never duplicate or lose
    silently.
    """

    def __init__(self, path, in_doubt: str = "flag"):
        if in_doubt not in ("flag", "apply", "skip"):
            raise ValueError(f"invalid in_doubt policy: {in_doubt}")
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._in_doubt = in_doubt
        self._states: dict[str, str] = {}   # signal_id -> WAL state
        self._load()

    def _load(self) -> None:
        if self._path.exists():
            for line in self._path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                    sid, st = d["signal_id"], d.get("state", W_APPLIED)
                    # applied overwrites intent (later confirmation)
                    if self._states.get(sid) != W_APPLIED:
                        self._states[sid] = st
                except json.JSONDecodeError:
                    continue

    def _flush(self) -> None:
        with open(self._path, "w", encoding="utf-8") as f:
            for sid in sorted(self._states):
                f.write(json.dumps(
                    {"signal_id": sid, "state": self._states[sid]},
                    separators=(",", ":")) + "\n")
            f.flush()
            os.fsync(f.fileno())

    # -- queries ---------------------------------------------------------
    def status(self, signal_id: str) -> str:
        """WAL state: none / intent / applied."""
        return self._states.get(signal_id, W_NONE)

    def already_applied(self, signal_id: str) -> bool:
        """Querying has no side effect."""
        return self.status(signal_id) == W_APPLIED

    def guard(self, signal_id: str) -> bool:
        """Application gate: True = you may apply.

        - applied -> False (already done).
        - none    -> True (new).
        - intent  -> IN-DOUBT: apply the policy (FLAG raises).
        """
        st = self.status(signal_id)
        if st == W_APPLIED:
            return False
        if st == W_QUARANTINE:
            return False  # parked: neither apply nor raise
        if st == W_INTENT:
            if self._in_doubt == "apply":
                return True
            if self._in_doubt == "skip":
                return False
            raise InDoubtSignal(
                f"signal {signal_id!r} in-doubt (intent without confirm): "
                f"the effect may have been applied; resolve it "
                f"explicitly (in_doubt=apply|skip or quarantine)")
        return True

    # -- writes ----------------------------------------------------------
    def record_intent(self, signal_id: str, detail: str = "") -> None:
        """Write-ahead: persists the intent BEFORE applying."""
        if self.status(signal_id) == W_APPLIED:
            return
        self._states[signal_id] = W_INTENT
        self._flush()

    def confirm_applied(self, signal_id: str, detail: str = "") -> None:
        """Confirms the applied effect (persisted)."""
        self._states[signal_id] = W_APPLIED
        self._flush()

    # -- quarantine of in-doubts ----------------------------------
    def in_doubts(self) -> list[str]:
        """In-doubt signal_ids (intent without confirm) — readable at
        boot without raising anything."""
        return sorted(sid for sid, st in self._states.items()
                      if st == W_INTENT)

    def quarantine(self, signal_id: str) -> None:
        """Parks an in-doubt pending a decision (persisted).

        After quarantining, ``guard`` returns False without raising:
        boot does not enter a crash-loop; the signal waits for
        ``resolve``.
        """
        if self.status(signal_id) != W_INTENT:
            raise ValueError(f"cannot quarantine {signal_id!r}: "
                             f"state {self.status(signal_id)!r}")
        self._states[signal_id] = W_QUARANTINE
        self._flush()

    def resolve(self, signal_id: str, applied: bool) -> None:
        """Closes a quarantine with the decision that was made.

        ``applied=True``  -> the effect WAS applied.
        ``applied=False`` -> not applied: the signal becomes
        applicable again (state none).
        """
        if self.status(signal_id) not in (W_QUARANTINE, W_INTENT):
            raise ValueError(f"there is no in-doubt or quarantine for {signal_id!r}")
        if applied:
            self._states[signal_id] = W_APPLIED
        else:
            del self._states[signal_id]
        self._flush()

    def record_applied(self, signal_id: str, detail: str = "") -> None:
        """Shortcut: intent+confirm in a single step."""
        self.confirm_applied(signal_id, detail)
