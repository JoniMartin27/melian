"""Tests for the declarative policy engine.
"""
import pytest

from melian.core.policy import Action, AuditLog, Policy, PolicyDecision, PolicyEngine, PolicyError


def make_policy() -> Policy:
    return Policy(
        name="test-policy",
        rules=(
            Policy.Rule(
                name="bloquear-destructivos",
                condition="effect in ['publish', 'git_remote']",
                action=Action.DENY,
                description="operaciones irreversibles requieren humano",
            ),
            Policy.Rule(
                name="aprobar-red",
                condition="effect == 'net'",
                action=Action.REQUIRE_APPROVAL,
                approvers=("supervisor",),
            ),
        ),
        default_action=Action.ALLOW,
    )


class TestPolicyEngine:
    def test_allow_by_default(self):
        eng = PolicyEngine(make_policy())
        d = eng.evaluate(effect="read", agent_id="ag-1")
        assert d.action is Action.ALLOW

    def test_deny_by_rule(self):
        eng = PolicyEngine(make_policy())
        d = eng.evaluate(effect="publish", agent_id="ag-1")
        assert d.action is Action.DENY
        assert d.rule_name == "bloquear-destructivos"

    def test_require_approval_names_approvers(self):
        eng = PolicyEngine(make_policy())
        d = eng.evaluate(effect="net", agent_id="ag-1")
        assert d.action is Action.REQUIRE_APPROVAL
        assert "supervisor" in d.approvers

    def test_conditions_over_arbitrary_attributes(self):
        pol = Policy(
            name="costes",
            rules=(
                Policy.Rule(
                    name="freno-coste",
                    condition="estimated_cost > 100",
                    action=Action.DENY,
                ),
            ),
            default_action=Action.ALLOW,
        )
        eng = PolicyEngine(pol)
        assert eng.evaluate(estimated_cost=150).action is Action.DENY
        assert eng.evaluate(estimated_cost=50).action is Action.ALLOW

    def test_the_first_rule_that_matches_wins(self):
        pol = Policy(
            name="orden",
            rules=(
                Policy.Rule(name="excepcion", condition="effect == 'net' and trusted", action=Action.ALLOW),
                Policy.Rule(name="general", condition="effect == 'net'", action=Action.DENY),
            ),
            default_action=Action.ALLOW,
        )
        eng = PolicyEngine(pol)
        assert eng.evaluate(effect="net", trusted=True).action is Action.ALLOW
        assert eng.evaluate(effect="net", trusted=False).action is Action.DENY

    def test_invalid_condition_fails_closed(self):
        """A broken rule never lets anything through: fail closed."""
        pol = Policy(
            name="rota",
            rules=(Policy.Rule(name="r", condition="esto no es python", action=Action.ALLOW),),
            default_action=Action.ALLOW,
        )
        eng = PolicyEngine(pol)
        with pytest.raises(PolicyError):
            eng.evaluate(effect="read")


class TestAuditLog:
    def test_every_evaluation_leaves_a_record(self):
        eng = PolicyEngine(make_policy(), audit=AuditLog())
        eng.evaluate(effect="read", agent_id="ag-1")
        eng.evaluate(effect="publish", agent_id="ag-2")
        entries = eng.audit.entries()
        assert len(entries) == 2
        assert entries[0].agent_id == "ag-1"
        assert entries[1].action is Action.DENY

    def test_the_record_contains_rule_and_context(self):
        eng = PolicyEngine(make_policy(), audit=AuditLog())
        eng.evaluate(effect="net", agent_id="ag-3", contract_id="C-1")
        e = eng.audit.entries()[-1]
        assert e.rule_name == "aprobar-red"
        assert e.context.get("contract_id") == "C-1"

    def test_the_record_is_immutable_and_integral(self):
        """tamper-evident — the chain hash detects changes."""
        audit = AuditLog()
        eng = PolicyEngine(make_policy(), audit=audit)
        eng.evaluate(effect="read", agent_id="ag-1")
        chain_before = audit.chain_digest()
        eng.evaluate(effect="net", agent_id="ag-2")
        chain_after = audit.chain_digest()
        assert chain_before != chain_after
