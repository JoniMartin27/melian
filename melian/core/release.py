"""Internal release pipeline .

Alpha (internal) -> Validation (audit) -> Production (approved).
With a verifiable checklist, tamper-evident receipts, and the
restricted-use policy until Production.

Distilled ideas:
- receipts and provenance of every governed action.
- state is serializable plain text (no DB).
- OpenSpec: proposal -> approval cycle with a record.
- hash chain — tampering with one receipt breaks
  the chain after it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class ReleaseError(Exception):
    """Actionable release error: the message says what is missing."""


class ReleaseStage(str, Enum):
    ALPHA = "alpha"
    VALIDATION = "validation"
    PRODUCTION = "production"


#: checklist required to move from Alpha to Validation
_ALPHA_CHECKLIST = ("tests", "coverage", "ci-green")
#: audit evidence required to move to Production
_VALIDATION_CHECKLIST = ("audit",)


@dataclass(frozen=True)
class ChecklistItem:
    name: str
    passed: bool
    detail: str


class ReleaseChecklist:
    """Verifiable checklist: named items with result and detail."""

    def __init__(self, required: tuple):
        self._required = tuple(required)
        self._items: dict[str, ChecklistItem] = {}

    def submit(self, name: str, passed: bool, detail: str = "") -> None:
        self._items[name] = ChecklistItem(name=name, passed=passed, detail=detail)

    def missing(self) -> list[str]:
        """Required items not yet approved (pending or failed)."""
        out = []
        for r in self._required:
            item = self._items.get(r)
            if item is None or not item.passed:
                out.append(r)
        return out

    def complete(self) -> bool:
        return not self.missing()


@dataclass(frozen=True)
class Receipt:
    """Receipt of a governed pipeline action."""
    action: str
    approved_by: str
    from_stage: str
    to_stage: str
    digest: str
    prev_digest: str
    payload: dict

    def to_dict(self) -> dict:
        return {
            "action": self.action, "approved_by": self.approved_by,
            "from": self.from_stage, "to": self.to_stage,
            "digest": self.digest, "prev": self.prev_digest,
            "payload": self.payload,
        }


class ReceiptChain:
    """Chain of hash-linked receipts (tamper-evident)."""

    def __init__(self) -> None:
        self._entries: list[Receipt] = []

    def append(self, action: str, approved_by: str, from_stage: str,
               to_stage: str, payload: Optional[dict] = None) -> Receipt:
        prev = self._entries[-1].digest if self._entries else "genesis"
        body = json.dumps(
            {"action": action, "by": approved_by, "from": from_stage,
             "to": to_stage, "payload": payload or {}, "prev": prev},
            sort_keys=True, separators=(",", ":"),
        )
        digest = hashlib.sha256(body.encode()).hexdigest()[:16]
        receipt = Receipt(
            action=action, approved_by=approved_by,
            from_stage=from_stage, to_stage=to_stage,
            digest=digest, prev_digest=prev, payload=dict(payload or {}),
        )
        self._entries.append(receipt)
        return receipt

    def entries(self) -> tuple:
        return tuple(self._entries)

    def integrity(self) -> bool:
        """Verifies that the chain has not been tampered with."""
        prev = "genesis"
        for r in self._entries:
            if r.prev_digest != prev:
                return False
            body = json.dumps(
                {"action": r.action, "by": r.approved_by, "from": r.from_stage,
                 "to": r.to_stage, "payload": r.payload, "prev": r.prev_digest},
                sort_keys=True, separators=(",", ":"),
            )
            expected = hashlib.sha256(body.encode()).hexdigest()[:16]
            if r.digest != expected:
                return False
            prev = r.digest
        return True


class ReleasePipeline:
    """Internal release lifecycle of the harness .

    - Alpha -> Validation: green technical checklist + approver.
    - Validation -> Production: audit evidence + approver.
    - An audit finding sends the harness back to Alpha.
    - Until Production, usage stays restricted to its own evolution.
    """

    def __init__(self) -> None:
        self._stage = ReleaseStage.ALPHA
        self._checklist = ReleaseChecklist(_ALPHA_CHECKLIST)
        self._validation_checklist = ReleaseChecklist(_VALIDATION_CHECKLIST)
        self._receipts = ReceiptChain()

    def stage(self) -> ReleaseStage:
        return self._stage

    def allowed_usage(self) -> str:
        """The release policy: usage policy by stage."""
        if self._stage is ReleaseStage.PRODUCTION:
            return "general-internal-use"
        return "own-evolution-only"

    # -- evidence -------------------------------------------------------
    def submit_evidence(self, name: str, passed: bool, detail: str = "") -> None:
        if self._stage is ReleaseStage.ALPHA:
            self._checklist.submit(name, passed, detail)
        else:
            self._validation_checklist.submit(name, passed, detail)

    def report_audit_finding(self, detail: str) -> None:
        """An audit finding sends the pipeline back to Alpha."""
        if self._stage is not ReleaseStage.VALIDATION:
            raise ReleaseError(
                "findings can only be reported during the audit (Validation)"
            )
        self._receipt = self._receipts.append(
            action="audit-finding", approved_by="auditor",
            from_stage=self._stage.value, to_stage=ReleaseStage.ALPHA.value,
            payload={"detail": detail},
        )
        self._stage = ReleaseStage.ALPHA
        self._checklist = ReleaseChecklist(_ALPHA_CHECKLIST)

    # -- promotion ---------------------------------------------------------
    def promote(self, approved_by: str) -> ReleaseStage:
        if not approved_by:
            raise ReleaseError("promotion requires an approver")
        target = {
            ReleaseStage.ALPHA: ReleaseStage.VALIDATION,
            ReleaseStage.VALIDATION: ReleaseStage.PRODUCTION,
        }.get(self._stage)
        if target is None:
            raise ReleaseError("Production is terminal: there are no further promotions")

        checklist = (self._checklist if self._stage is ReleaseStage.ALPHA
                     else self._validation_checklist)
        if not checklist.complete():
            missing = ", ".join(checklist.missing())
            raise ReleaseError(
                f"incomplete checklist to leave {self._stage.value}: "
                f"missing {missing}. Resolve the evidence before promoting"
            )
        self._receipts.append(
            action="promote", approved_by=approved_by,
            from_stage=self._stage.value, to_stage=target.value,
            payload={"checklist": checklist.missing() or "complete"},
        )
        self._stage = target
        return self._stage

    # -- receipts ------------------------------------------------------------
    def receipts(self) -> tuple:
        return self._receipts.entries()

    def receipts_integrity(self) -> bool:
        return self._receipts.integrity()
