"""Declarative policy engine.

A single decision point shared by the HOTL (F4) and the Budget
policies are data, not prompts.

Distilled ideas:
- `govern(x, policy)`; declarative rules with
  allow / deny / require_approval and named approvers.
- the gate outside the model; fail-closed.
- tamper-evident audit log (hash chain).
- Approval as a durable node of the flow.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class PolicyError(Exception):
    """Malformed policy or broken rule: ALWAYS fails closed."""


class Action(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


@dataclass(frozen=True)
class PolicyDecision:
    """Result of evaluating a request against the policy."""
    action: Action
    rule_name: Optional[str]      # None if the default decided
    approvers: tuple = ()
    reason: str = ""


@dataclass(frozen=True)
class AuditEntry:
    """Immutable record of a policy decision ."""
    agent_id: str
    action: Action
    rule_name: Optional[str]
    context: dict
    prev_digest: str
    digest: str


class AuditLog:
    """Chain of hash-linked entries: tamper-evident.

    Each entry includes the digest of the previous one; altering any
    entry breaks the entire chain after it.
    """

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []

    def record(self, agent_id: str, decision: PolicyDecision, context: dict) -> None:
        prev = self._entries[-1].digest if self._entries else "genesis"
        payload = json.dumps(
            {"agent_id": agent_id, "action": decision.action.value,
             "rule": decision.rule_name, "context": context, "prev": prev},
            sort_keys=True, separators=(",", ":"),
        )
        digest = hashlib.sha256(payload.encode()).hexdigest()[:16]
        self._entries.append(
            AuditEntry(
                agent_id=agent_id,
                action=decision.action,
                rule_name=decision.rule_name,
                context=dict(context),
                prev_digest=prev,
                digest=digest,
            )
        )

    def entries(self) -> tuple:
        return tuple(self._entries)

    def chain_digest(self) -> str:
        return self._entries[-1].digest if self._entries else "genesis"


class Policy:
    """Declarative policy: ordered rules + default action.

    The first rule whose condition matches decides; if none matches,
    `default_action` decides.
    """

    @dataclass(frozen=True)
    class Rule:
        name: str
        condition: str          # expression over the evaluated attributes
        action: Action
        approvers: tuple = ()
        description: str = ""

    name: str
    rules: tuple
    default_action: Action = Action.ALLOW

    def __init__(self, name: str, rules: tuple, default_action: Action = Action.ALLOW):
        if not name:
            raise PolicyError("the policy needs a name")
        for r in rules:
            if not getattr(r, "condition", None):
                raise PolicyError(f"rule {getattr(r, 'name', '?')!r} missing condition")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "rules", rules)
        object.__setattr__(self, "default_action", default_action)


#: attributes allowed in conditions (bounded evaluation space)
_SAFE_BUILTINS = {"len": len, "abs": abs, "min": min, "max": max}


class PolicyEngine:
    """Evaluates requests against a policy; fails closed.

    `evaluate(**context)` receives arbitrary attributes (effect,
    estimated_cost, contract_id, agent_id, ...). Conditions are
    evaluated in a bounded space: if a condition is broken,
    PolicyError is raised — it is NEVER let through by mistake.
    """

    def __init__(self, policy: Policy, audit: Optional[AuditLog] = None):
        self.policy = policy
        self.audit = audit or AuditLog()

    def evaluate(self, **context) -> PolicyDecision:
        try:
            decision = self._decide(context)
        except PolicyError:
            raise
        except Exception as e:  # broken condition: fail closed
            raise PolicyError(
                f"malformed rule in policy '{self.policy.name}': {e}"
            ) from e
        self.audit.record(
            agent_id=str(context.get("agent_id", "unknown")),
            decision=decision,
            context=context,
        )
        return decision

    def _decide(self, context: dict) -> PolicyDecision:
        for rule in self.policy.rules:
            try:
                matched = bool(eval(rule.condition, {"__builtins__": {}}, {**_SAFE_BUILTINS, **context}))  # noqa: S307
            except Exception as e:
                raise PolicyError(
                    f"invalid condition in rule '{rule.name}' "
                    f"of '{self.policy.name}': {e}"
                ) from e
            if matched:
                return PolicyDecision(
                    action=rule.action,
                    rule_name=rule.name,
                    approvers=rule.approvers,
                    reason=rule.description,
                )
        return PolicyDecision(
            action=self.policy.default_action,
            rule_name=None,
            reason="policy default",
        )
