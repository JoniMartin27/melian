"""Contract State Machine (SMC).

The contract is a persistent state object, not a text: it answers
the 6 questions (why, where, what it may do, what it must never do,
until when/how much, how we will know it went well) and its transitions
are owned by THIS code, never by the model.

Distilled ideas:
- contract = authorization; vocabulary of effects;
  6 questions; hash fingerprint; expiry/budget/revocation.
- sized by resumability, not by size.
- subcontracts with a bounded inherited budget.
- the amendment (amend) is versioned and carries an approver.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class ContractError(Exception):
    """Actionable contract error: the message says what to do ."""


class Effect(str, Enum):
    """Vocabulary of effects: the unit of authorization.

    E0-flow: THINK/READ with nobody. E1: DRAFT. E2: WRITE/EXECUTE/GIT_LOCAL
    with a contract. E3: NET/PUBLISH/REMOTE. E4 (money, irreversible
    actions) is out of scope for the harness by design.
    """

    THINK = "think"          # reasoning, no external effects
    READ = "read"
    DRAFT = "draft"          # draft zones
    WRITE = "write"
    EXECUTE = "execute"
    GIT_LOCAL = "git_local"
    NET = "net"
    GIT_REMOTE = "git_remote"
    PUBLISH = "publish"
    DELEGATE = "delegate"


class ContractState(str, Enum):
    DRAFTING = "drafting"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


#: States from which a contract can be revoked without further process.
_ACTIVE_STATES = (ContractState.ACTIVE, ContractState.PAUSED, ContractState.DRAFTING)


@dataclass(frozen=True)
class Postcondition:
    """How we will know it went well: verifiable by command."""
    id: str
    description: str
    check_command: str


@dataclass(frozen=True)
class Amendment:
    """Record of an approved amendment: version + approver."""
    version: int
    approved_by: str
    reason: str
    changes: dict


@dataclass(frozen=True)
class Contract:
    """Agentic execution contract.

    Immutable: every modification goes through `amend`, which creates a
    new version with a different fingerprint and records who approved it.
    """
    contract_id: str
    purpose: str                              # 1) why
    scope_paths: tuple                        # 2) where
    allowed_effects: tuple                    # 3) what it may do
    allowed_commands: tuple                   #    exact commands allowed
    forbidden_effects: tuple                  # 4) what it must never do
    budget_effects: int                       # 5) how much (effects, not tokens)
    expires_at: str                           # 5) until when (ISO 8601)
    postconditions: tuple                     # 6) how we will know it went well
    parent_id: Optional[str] = None           # subcontract of...
    version: int = 1
    amendments: tuple = ()
    state: ContractState = ContractState.DRAFTING

    def __post_init__(self):
        errors = []
        if not self.purpose:
            errors.append("purpose is required (1: why)")
        # valid effects, no contradictions
        valid = set(Effect)
        for e in self.allowed_effects:
            if e not in valid:
                errors.append(f"unknown effect in allowed: {e!r}")
        for e in self.forbidden_effects:
            if e not in valid:
                errors.append(f"unknown effect in forbidden: {e!r}")
        both = set(self.allowed_effects) & set(self.forbidden_effects)
        if both:
            errors.append(f"effects both allowed AND forbidden: {sorted(both)}")
        if not self.postconditions:
            errors.append("postconditions is required (6: how we will know it went well)")
        if not self.expires_at:
            errors.append("expires_at is required (5: until when)")
        if self.budget_effects <= 0:
            errors.append("budget_effects must be > 0 (5: how much)")
        if errors:
            raise ContractError("; ".join(errors))

    def amend(self, **changes) -> "Contract":
        """Versioned amendment: never mutates, always a new version.

        Records the approver and reason; the new version's fingerprint
        will be different, tying what was approved to what was seen.
        """
        approved_by = changes.pop("approved_by", "unknown")
        reason = changes.pop("reason", "")
        merged = dict(
            contract_id=self.contract_id,
            purpose=self.purpose,
            scope_paths=self.scope_paths,
            allowed_effects=self.allowed_effects,
            allowed_commands=self.allowed_commands,
            forbidden_effects=self.forbidden_effects,
            budget_effects=self.budget_effects,
            expires_at=self.expires_at,
            postconditions=self.postconditions,
            parent_id=self.parent_id,
            version=self.version + 1,
            amendments=self.amendments,
            state=self.state,
        )
        # an amendment that reopens a failed contract returns it to paused
        if merged["state"] is ContractState.FAILED and "budget_effects" in changes:
            merged["state"] = ContractState.PAUSED
        merged.update(changes)
        record = Amendment(
            version=self.version + 1,
            approved_by=approved_by,
            reason=reason,
            changes={k: str(v) for k, v in changes.items()},
        )
        merged["amendments"] = self.amendments + (record,)
        return Contract(**merged)


def fingerprint(contract: Contract) -> str:
    """Fingerprint: ties what the human sees to what gets approved.

    Any change to any field alters the fingerprint; approval is issued
    against the fingerprint, not against a paraphrased summary.
    """
    payload = json.dumps(
        {
            "contract_id": contract.contract_id,
            "purpose": contract.purpose,
            "scope_paths": list(contract.scope_paths),
            "allowed_effects": sorted(e.value for e in contract.allowed_effects),
            "allowed_commands": sorted(contract.allowed_commands),
            "forbidden_effects": sorted(e.value for e in contract.forbidden_effects),
            "budget_effects": contract.budget_effects,
            "expires_at": contract.expires_at,
            "postconditions": [
                {"id": p.id, "description": p.description, "check": p.check_command}
                for p in contract.postconditions
            ],
            "parent_id": contract.parent_id,
            "version": contract.version,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _is_expired(contract: Contract) -> bool:
    try:
        exp = datetime.fromisoformat(contract.expires_at.replace("Z", "+00:00"))
    except ValueError:
        raise ContractError(f"expires_at is not valid ISO 8601: {contract.expires_at!r}")
    return datetime.now(timezone.utc) >= exp


class StateMachine:
    """Owns the contract transitions : the model does not vote."""

    @staticmethod
    def state(contract: Contract) -> ContractState:
        return contract.state

    def approve(self, contract: Contract) -> Contract:
        self._require(contract, ContractState.DRAFTING, "approve")
        if _is_expired(contract):
            raise ContractError(
                f"contract {contract.contract_id} has already expired "
                f"({contract.expires_at}): renew with amend before approving"
            )
        return replace(contract, state=ContractState.ACTIVE)

    def pause(self, contract: Contract, reason: str = "") -> Contract:
        self._require(contract, ContractState.ACTIVE, "pause")
        return replace(contract, state=ContractState.PAUSED)

    def resume(self, contract: Contract) -> Contract:
        self._require(contract, ContractState.PAUSED, "resume")
        if _is_expired(contract):
            raise ContractError(
                f"contract {contract.contract_id} has expired: it cannot be resumed, renew with amend"
            )
        return replace(contract, state=ContractState.ACTIVE)

    def complete(self, contract: Contract) -> Contract:
        self._require(contract, ContractState.ACTIVE, "complete")
        return replace(contract, state=ContractState.COMPLETED)

    def fail(self, contract: Contract, reason: str = "") -> Contract:
        self._require(contract, ContractState.ACTIVE, "fail")
        return replace(contract, state=ContractState.FAILED)

    def reject(self, contract: Contract, reason: str = "") -> Contract:
        self._require(contract, ContractState.DRAFTING, "reject")
        return replace(contract, state=ContractState.FAILED)

    def revoke(self, contract: Contract, reason: str = "") -> Contract:
        """Stopping is always allowed and immediate."""
        if contract.state not in _ACTIVE_STATES:
            raise ContractError(
                f"revoking requires an active state; {contract.contract_id} "
                f"is in {contract.state.value} (terminal)"
            )
        return replace(contract, state=ContractState.FAILED)

    @staticmethod
    def _require(contract: Contract, expected: ContractState, op: str) -> None:
        if contract.state is not expected:
            raise ContractError(
                f"{op} requires state {expected.value}; "
                f"{contract.contract_id} is in {contract.state.value}. "
                f"See the cycle Drafting->Active->Paused->Completed/Failed"
            )
