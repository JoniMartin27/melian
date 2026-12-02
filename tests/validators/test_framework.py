"""Tests for the validation framework.
"""
import pytest

from melian.validators.framework import (
    Candidate,
    Evidence,
    RiskLevel,
    ValidationFramework,
    VerificationError,
)


def make_candidate(author: str = "agente-1", risk: RiskLevel = RiskLevel.MEDIUM) -> Candidate:
    return Candidate(
        candidate_id="cand-1",
        author_agent=author,
        lineage="abc123",
        revision="r1",
        diff="--- a\n+++ b\n@@\n+fixed",
        risk=risk,
    )


def passing_check(name: str = "tests"):
    def _check(candidate: Candidate) -> Evidence:
        return Evidence(source=name, passed=True, detail="ok")
    _check.__name__ = name
    return _check


def failing_check(name: str = "lint"):
    def _check(candidate: Candidate) -> Evidence:
        return Evidence(source=name, passed=False, detail="3 errores")
    _check.__name__ = name
    return _check


class TestCandidateFreezing:
    """the review belongs to the exact version, not the worktree."""

    def test_the_candidate_is_immutable(self):
        c = make_candidate()
        with pytest.raises(Exception):
            c.risk = RiskLevel.HIGH

    def test_the_evidence_records_lineage_and_revision(self):
        fw = ValidationFramework()
        fw.register_verifier("tests", passing_check())
        report = fw.validate(make_candidate())
        assert report.candidate.lineage == "abc123"
        assert report.candidate.revision == "r1"
        assert all(e.passed for e in report.evidence)


class TestIndependentVerifier:
    """the author of a change never verifies their own change."""

    def test_verifier_same_as_the_author_rejected(self):
        fw = ValidationFramework()

        def mi_check(c: Candidate) -> Evidence:
            return Evidence(source="self", passed=True, detail="")

        fw.register_verifier("self-check", mi_check)
        with pytest.raises(VerificationError, match="independent"):
            fw.validate(make_candidate(author="agente-1"), verifier_agent="agente-1")

    def test_verifier_different_from_the_author_accepted(self):
        fw = ValidationFramework()
        fw.register_verifier("tests", passing_check())
        report = fw.validate(make_candidate(author="agente-1"), verifier_agent="agente-2")
        assert report.verifier_agent == "agente-2"
        assert report.passed


class TestProportionalDepth:
    """passive = 0 lenses; medium = 1; high = 4 (4R)."""

    def test_passive_risk_without_verifiers(self):
        fw = ValidationFramework()
        fw.register_verifier("deep-review", passing_check())
        report = fw.validate(make_candidate(risk=RiskLevel.PASSIVE))
        # passive: no verifier is paid for
        assert report.evidence == () or all(
            e.source == "structural" for e in report.evidence
        )

    def test_high_risk_requires_the_4_4r_lenses(self):
        fw = ValidationFramework()
        for lens in ("risk", "resilience", "readability", "reliability"):
            fw.register_verifier(f"4R-{lens}", passing_check(f"4R-{lens}"))
        report = fw.validate(make_candidate(risk=RiskLevel.HIGH))
        sources = {e.source for e in report.evidence}
        assert any("4R" in s for s in sources)

    def test_if_one_lens_fails_the_validation_fails(self):
        fw = ValidationFramework()
        fw.register_verifier("4R-risk", passing_check())
        fw.register_verifier("4R-readability", failing_check())
        report = fw.validate(make_candidate(risk=RiskLevel.HIGH))
        assert not report.passed


class TestStrictEvidence:
    """strict mode fails on weak or missing evidence."""

    def test_strict_without_evidence_fails(self):
        fw = ValidationFramework()
        # HIGH risk with no verifier registered
        with pytest.raises(VerificationError, match="[Ii]nsufficient evidence"):
            fw.validate(make_candidate(risk=RiskLevel.HIGH), strict=True)

    def test_strict_with_complete_evidence_passes(self):
        fw = ValidationFramework()
        for lens in ("risk", "resilience", "readability", "reliability"):
            fw.register_verifier(f"4R-{lens}", passing_check(f"4R-{lens}"))
        report = fw.validate(make_candidate(risk=RiskLevel.HIGH), strict=True)
        assert report.passed

    def test_no_strict_tolerant_of_partial_evidence(self):
        fw = ValidationFramework()
        fw.register_verifier("tests", passing_check())
        report = fw.validate(make_candidate(risk=RiskLevel.HIGH), strict=False)
        # without strict: it passes with whatever is there (per the registered checks)
        assert report.passed


class TestAcceptance:
    def test_one_failed_check_sinks_the_report(self):
        fw = ValidationFramework()
        fw.register_verifier("tests", passing_check())
        fw.register_verifier("lint", failing_check())
        report = fw.validate(make_candidate())
        assert not report.passed
        detalles = {e.source: e.detail for e in report.evidence}
        assert detalles["lint"] == "3 errores"

    def test_the_report_is_serializable_for_the_contract(self):
        """The evidence travels with the contract (F8: receipts)."""
        import json
        fw = ValidationFramework()
        fw.register_verifier("tests", passing_check())
        report = fw.validate(make_candidate())
        data = json.dumps(report.to_dict())
        assert "cand-1" in data and "agente" in data
