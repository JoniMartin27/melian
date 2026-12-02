"""Tests for the Contract State Machine — transitions owned by
code, not by the model .

Cycle: Drafting -> Active -> Paused -> Completed/Failed.
Pauses due to: exhausted budget, human signal, revocation.
"""
from datetime import datetime, timedelta, timezone

import pytest

from melian.core.smc import Contract, ContractError, ContractState, Effect, Postcondition, StateMachine


def make_contract(expires_in_hours=48) -> Contract:
    expires = (datetime.now(timezone.utc) + timedelta(hours=expires_in_hours)).isoformat()
    return Contract(
        contract_id="C-0001",
        purpose="proposito de prueba",
        scope_paths=("~/proyecto",),
        allowed_effects=(Effect.READ, Effect.WRITE),
        allowed_commands=("cargo test",),
        forbidden_effects=(Effect.NET,),
        budget_effects=100,
        expires_at=expires,
        postconditions=(Postcondition(id="p1", description="ok", check_command="true"),),
    )


@pytest.fixture
def smc():
    return StateMachine()


class TestTransitions:
    def test_full_lifecycle(self, smc):
        c = make_contract()
        c = smc.approve(c)          # Drafting -> Active
        assert smc.state(c) is ContractState.ACTIVE
        c = smc.pause(c, reason="presupuesto agotado")
        assert smc.state(c) is ContractState.PAUSED
        c = smc.resume(c)           # Paused -> Active
        assert smc.state(c) is ContractState.ACTIVE
        c = smc.complete(c)         # Active -> Completed
        assert smc.state(c) is ContractState.COMPLETED

    def test_drafting_to_failed_by_rejection(self, smc):
        c = smc.reject(make_contract(), reason="fuera de alcance")
        assert smc.state(c) is ContractState.FAILED

    def test_active_to_failed_on_drift(self, smc):
        c = smc.approve(make_contract())
        c = smc.fail(c, reason="deriva detectada por Watchtower")
        assert smc.state(c) is ContractState.FAILED


class TestTransitionsInvalidas:
    """Every rejection says what to do (errors are actionable)."""

    def test_cannot_complete_from_drafting(self, smc):
        with pytest.raises(ContractError, match="Active"):
            smc.complete(make_contract())

    def test_cannot_pause_what_is_already_paused(self, smc):
        c = smc.pause(smc.approve(make_contract()), reason="test")
        with pytest.raises(ContractError):
            smc.pause(c, reason="otra vez")

    def test_cannot_resume_what_is_not_paused(self, smc):
        with pytest.raises(ContractError, match="Paused"):
            smc.resume(make_contract())

    def test_terminal_state_does_not_transition(self, smc):
        c = smc.complete(smc.approve(make_contract()))
        for op, args in [("pause", {"reason": "x"}), ("resume", {}), ("complete", {}), ("fail", {"reason": "x"})]:
            with pytest.raises(ContractError):
                getattr(smc, op)(c, **args)


class TestExpiryAndRevocation:
    def test_the_expired_contract_cannot_be_activated(self, smc):
        c = make_contract(expires_in_hours=-1)  # ya caducado
        with pytest.raises(ContractError, match="expired"):
            smc.approve(c)

    def test_immediate_revocation_from_any_active_state(self, smc):
        c = smc.approve(make_contract())
        c = smc.revoke(c, reason="humano lo pide")
        assert smc.state(c) is ContractState.FAILED

    def test_revocation_is_reversible_by_extension(self, smc):
        """Revoking != killing: an amendment can reopen the contract."""
        c = smc.revoke(smc.approve(make_contract()), reason="stop")
        c2 = c.amend(budget_effects=50, approved_by="humano", reason="reapertura")
        c2 = smc.resume(c2)
        assert smc.state(c2) is ContractState.ACTIVE


class TestSizedByResumability:
    """a unit of work is big only if it cannot be resumed
    from its diff; sizing never depends on the number of files."""

    def test_subcontracts_nest(self):
        padre = make_contract()
        hijo = Contract(
            contract_id="C-0001.1",
            purpose="subtarea del padre",
            scope_paths=("~/proyecto",),
            allowed_effects=(Effect.READ,),
            allowed_commands=("cargo test",),
            forbidden_effects=(Effect.WRITE, Effect.NET),
            budget_effects=50,
            expires_at=padre.expires_at,
            postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
            parent_id="C-0001",
        )
        assert hijo.parent_id == "C-0001"
        assert hijo.budget_effects <= padre.budget_effects  # presupuesto heredado acotado
