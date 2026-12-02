"""Multi-modal validation framework.

Validates candidates (changes produced by a contract) with
independent verifiers, depth proportional to risk, and serializable
evidence.

Distilled ideas:
- independent verifier — never the author model.
- the candidate is frozen (lineage + revision)
  before reviewing it; the evidence belongs to the exact version.
- depth proportional to risk (0/1/4 lenses).
- strict mode — fail on weak evidence.
- SWE-bench: acceptance = an executable suite, not opinion.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Callable, Optional


class VerificationError(Exception):
    """Actionable verification error: validation cannot proceed."""


class RiskLevel(IntEnum):
    """Risk level of the candidate."""
    PASSIVE = 0     # read/structure: 0 lenses
    MEDIUM = 1      # normal change: 1 lens
    HIGH = 2        # data/security/shared contracts: 4 lenses (4R)


#: 4R lenses required at HIGH risk (RDD)
FOUR_R_LENSES = ("risk", "resilience", "readability", "reliability")


@dataclass(frozen=True)
class Candidate:
    """The frozen artifact being validated.

    `lineage` + `revision` tie the evidence to the EXACT version of
    the change — not to the worktree of a moment ago.
    """
    candidate_id: str
    author_agent: str
    lineage: str
    revision: str
    diff: str
    risk: RiskLevel = RiskLevel.MEDIUM


@dataclass(frozen=True)
class Evidence:
    """Evidence produced by a verifier (SWE-bench: executable)."""
    source: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ValidationReport:
    """Full result of validating a candidate."""
    candidate: Candidate
    evidence: tuple
    verifier_agent: str
    passed: bool

    def to_dict(self) -> dict:
        """Serializable: the evidence travels with the contract (F8)."""
        return {
            "candidate_id": self.candidate.candidate_id,
            "author": self.candidate.author_agent,
            "lineage": self.candidate.lineage,
            "revision": self.candidate.revision,
            "risk": int(self.candidate.risk),
            "verifier": self.verifier_agent,
            "passed": self.passed,
            "evidence": [
                {"source": e.source, "passed": e.passed, "detail": e.detail}
                for e in self.evidence
            ],
        }


class ValidationFramework:
    """Verifier registry + validation with risk-proportional depth."""

    def __init__(self) -> None:
        self._verifiers: dict[str, Callable[[Candidate], Evidence]] = {}

    def register_verifier(self, name: str,
                          check: Callable[[Candidate], Evidence]) -> None:
        self._verifiers[name] = check

    # -- lens selection by risk ---------------------------
    def _required_verifiers(self, risk: RiskLevel) -> list[str]:
        if risk is RiskLevel.PASSIVE:
            return []
        base = [n for n in self._verifiers if not n.startswith("4R-")]
        if risk is RiskLevel.MEDIUM:
            return base
        # HIGH: base + the available 4R
        four_r = [n for n in self._verifiers if n.startswith("4R-")]
        return base + four_r

    def validate(self, candidate: Candidate,
                 verifier_agent: str = "verifier-1",
                 strict: bool = False) -> ValidationReport:
        """Validate a frozen candidate.

        Rules:
        - The verifier can NEVER be the author.
        - Depth is decided by the candidate's risk.
        - strict=True demands complete evidence for the risk level: without evidence, validation does not proceed.
        """
        if verifier_agent == candidate.author_agent:
            raise VerificationError(
                f"verification not independent: {verifier_agent} cannot "
                f"validate its own change ({candidate.candidate_id}); "
                f"use a different verifier agent"
            )

        required = self._required_verifiers(candidate.risk)
        if strict and not required:
            raise VerificationError(
                f"insufficient evidence for risk "
                f"{candidate.risk.name} in {candidate.candidate_id}: "
                f"register the required verifiers "
                f"(4R: {', '.join(FOUR_R_LENSES)})"
            )

        evidence = tuple(
            self._verifiers[name](candidate) for name in required
        )
        passed = all(e.passed for e in evidence) if evidence else (
            not strict and candidate.risk is RiskLevel.PASSIVE
        ) or (not strict)
        return ValidationReport(
            candidate=candidate,
            evidence=evidence,
            verifier_agent=verifier_agent,
            passed=passed,
        )
