"""Tests for the internal release pipeline .

Alpha (internal) -> Validation (audit) -> Production (approved).
Tamper-evident receipts for every governed action; a verifiable
checklist; use restricted to its own evolution until Production.
"""
import pytest

from melian.core.release import (
    ReceiptChain,
    ReleaseChecklist,
    ReleaseError,
    ReleasePipeline,
    ReleaseStage,
)


class TestReleasePipeline:
    def test_starts_in_alpha(self):
        pipe = ReleasePipeline()
        assert pipe.stage() is ReleaseStage.ALPHA

    def test_alpha_to_validation_with_green_checklist(self):
        pipe = ReleasePipeline()
        pipe.submit_evidence("tests", passed=True, detail="126 tests")
        pipe.submit_evidence("coverage", passed=True, detail="97%")
        pipe.submit_evidence("ci-green", passed=True, detail="main sostenido")
        pipe.promote(approved_by="owner")
        assert pipe.stage() is ReleaseStage.VALIDATION

    def test_promotion_without_evidence_rejected(self):
        pipe = ReleasePipeline()
        with pytest.raises(ReleaseError, match="[Cc]hecklist"):
            pipe.promote(approved_by="owner")

    def test_validation_to_production_requires_an_approver(self):
        pipe = ReleasePipeline()
        for e in ("tests", "coverage", "ci-green"):
            pipe.submit_evidence(e, passed=True, detail="ok")
        pipe.promote(approved_by="owner")
        # audit finding: promotion requires resolving it
        pipe.submit_evidence("audit", passed=True, detail="sin hallazgos")
        pipe.promote(approved_by="owner")
        assert pipe.stage() is ReleaseStage.PRODUCTION

    def test_audit_finding_returns_to_alpha(self):
        pipe = ReleasePipeline()
        for e in ("tests", "coverage", "ci-green"):
            pipe.submit_evidence(e, passed=True, detail="ok")
        pipe.promote(approved_by="owner")
        pipe.report_audit_finding("SEV-1: evidencia incompleta en F5")
        assert pipe.stage() is ReleaseStage.ALPHA

    def test_the_restricted_requirement_can_be_queried(self):
        """the release policy: hasta Produccion, solo su propia evolucion."""
        pipe = ReleasePipeline()
        assert pipe.allowed_usage() == "own-evolution-only"
        for e in ("tests", "coverage", "ci-green"):
            pipe.submit_evidence(e, passed=True, detail="ok")
        pipe.promote(approved_by="owner")
        # the audit can only be submitted during Validation
        pipe.submit_evidence("audit", passed=True, detail="sin hallazgos")
        pipe.promote(approved_by="owner")
        assert pipe.allowed_usage() == "general-internal-use"


class TestChecklist:
    def test_the_checklist_is_verifiable_and_reports_pending(self):
        cl = ReleaseChecklist(required=("tests", "coverage", "ci-green"))
        cl.submit("tests", passed=True, detail="126")
        pendientes = cl.missing()
        assert set(pendientes) == {"coverage", "ci-green"}

    def test_one_failed_item_keeps_the_checklist_red(self):
        cl = ReleaseChecklist(required=("tests",))
        cl.submit("tests", passed=False, detail="1 fallo")
        assert not cl.complete()


class TestReceiptChain:
    """Every governed action leaves a chained receipt."""

    def test_every_promotion_leaves_a_receipt(self):
        pipe = ReleasePipeline()
        for e in ("tests", "coverage", "ci-green"):
            pipe.submit_evidence(e, passed=True, detail="ok")
        pipe.promote(approved_by="dueno")
        receipts = pipe.receipts()
        assert len(receipts) == 1
        r = receipts[0]
        assert r.action == "promote"
        assert r.approved_by == "dueno"
        assert r.from_stage == "alpha" and r.to_stage == "validation"

    def test_the_chain_detects_tampering(self):
        pipe = ReleasePipeline()
        for e in ("tests", "coverage", "ci-green"):
            pipe.submit_evidence(e, passed=True, detail="ok")
        pipe.promote(approved_by="a")
        assert pipe.receipts_integrity() is True
        # tamper with an internal receipt
        pipe._receipts._entries[0] = pipe._receipts._entries[0].__class__(
            action="promote", approved_by="falsificador",
            from_stage="alpha", to_stage="validation",
            digest="0" * 16, prev_digest="genesis", payload={},
        )
        assert pipe.receipts_integrity() is False

    def test_receipts_are_serializable(self):
        import json
        pipe = ReleasePipeline()
        for e in ("tests", "coverage", "ci-green"):
            pipe.submit_evidence(e, passed=True, detail="ok")
        pipe.promote(approved_by="a")
        data = json.dumps([r.to_dict() for r in pipe.receipts()])
        assert "promote" in data
