"""Tests for the contract schema — The 6 questions.

A contract answers: what for, where, what it may do (effects and
commands), what never, until when/how much, and how we will know it
went well.
"""
import pytest

from melian.core.smc import (
    Contract,
    ContractError,
    Effect,
    Postcondition,
    fingerprint,
)


def make_contract(**overrides) -> Contract:
    base = dict(
        contract_id="C-0001",
        purpose="Integrar ramas revisadas y buscar causa raiz",
        scope_paths=("~/proyecto",),
        allowed_effects=(Effect.READ, Effect.WRITE, Effect.EXECUTE),
        allowed_commands=("cargo test", "git merge --no-ff agent/*"),
        forbidden_effects=(Effect.NET, Effect.PUBLISH),
        budget_effects=300,
        expires_at="2026-12-05T23:59:00Z",
        postconditions=(
            Postcondition(
                id="verificado",
                description="todos los tests en verde",
                check_command="cargo test",
            ),
        ),
    )
    base.update(overrides)
    return Contract(**base)


class TestSchemaSixQuestions:
    def test_purpose_is_required(self):
        with pytest.raises(ContractError):
            make_contract(purpose="")

    def test_unknown_effect_rejected(self):
        with pytest.raises(ContractError):
            make_contract(allowed_effects=("teletransporte",))

    def test_effect_forbidden_and_allowed_at_once(self):
        """An effect cannot be allowed and vetoed at the same time."""
        with pytest.raises(ContractError):
            make_contract(
                allowed_effects=(Effect.READ, Effect.NET),
                forbidden_effects=(Effect.NET,),
            )

    def test_postconditions_required(self):
        with pytest.raises(ContractError):
            make_contract(postconditions=())

    def test_expiry_required(self):
        with pytest.raises(ContractError):
            make_contract(expires_at=None)


class TestFingerprint:
    def test_the_fingerprint_is_deterministic(self):
        assert fingerprint(make_contract()) == fingerprint(make_contract())

    def test_the_fingerprint_changes_if_any_field_changes(self):
        h1 = fingerprint(make_contract())
        h2 = fingerprint(make_contract(purpose="otro proposito"))
        h3 = fingerprint(make_contract(budget_effects=301))
        h4 = fingerprint(make_contract(allowed_effects=(Effect.READ,)))
        assert len({h1, h2, h3, h4}) == 4, "cada campo altera la huella"

    def test_the_fingerprint_is_short_and_hexadecimal(self):
        h = fingerprint(make_contract())
        assert len(h) == 16 and all(c in "0123456789abcdef" for c in h)


class TestVersionedExtensions:
    def test_the_extension_creates_a_new_version_with_a_different_fingerprint(self):
        c1 = make_contract()
        c2 = c1.amend(budget_effects=600)
        assert c2.version == c1.version + 1
        assert fingerprint(c1) != fingerprint(c2)
        assert c2.budget_effects == 600

    def test_the_extension_records_approver_and_reason(self):
        c2 = make_contract().amend(
            budget_effects=600, approved_by="humano", reason="mas alcance"
        )
        assert c2.amendments[0].approved_by == "humano"
        assert c2.amendments[0].reason == "mas alcance"

    def test_the_base_contract_is_immutable(self):
        c1 = make_contract()
        with pytest.raises(Exception):
            c1.purpose = "cambiado"
