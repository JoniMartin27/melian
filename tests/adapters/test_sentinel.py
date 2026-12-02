"""Tests for the Budget Sentinel.

Middleware over IModelProvider that consumes the policy engine
(F4): checks budget before, records consumption after, brakes when
exhausted and only resumes with a signed expansion (fingerprint,.
"""
import pytest

from melian.adapters.base import ModelRequest, ModelResponse, Usage
from melian.adapters.middleware.sentinel import BudgetExhausted, BudgetLedger, BudgetSentinel
from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.stub import StubProvider


def make_request(cost: float = 1.0, contract_id: str = "C-1") -> ModelRequest:
    return ModelRequest(
        prompt="trabajo",
        metadata={"contract_id": contract_id, "estimated_cost": cost},
    )


class TestLedger:
    def test_records_consumption_per_level(self):
        ledger = BudgetLedger(budget=100.0)
        ledger.charge(contract_id="C-1", spec_id="S-1", amount=3.0)
        ledger.charge(contract_id="C-1", spec_id="S-2", amount=4.0)
        ledger.charge(contract_id="C-2", spec_id="S-1", amount=5.0)
        assert ledger.spent_for(contract="C-1") == 7.0
        assert ledger.spent_for(contract="C-1", spec="S-1") == 3.0
        assert ledger.spent_for(contract="C-2") == 5.0

    def test_remaining_balance(self):
        ledger = BudgetLedger(budget=100.0)
        ledger.charge(contract_id="C-1", spec_id="S", amount=30.0)
        assert ledger.remaining_for(contract="C-1") == 70.0

    def test_the_report_reconciles_with_the_charges(self):
        """F5 exit criterion: the reports match what was intercepted."""
        ledger = BudgetLedger(budget=100.0)
        for i in range(10):
            ledger.charge(contract_id="C-1", spec_id=f"S-{i}", amount=1.5)
        report = ledger.report()
        assert report["C-1"]["total"] == 15.0
        assert sum(v for v in report["C-1"]["specs"].values()) == 15.0


class TestSentinel:
    def _pipeline(self, budget=5.0, scripted=None):
        ledger = BudgetLedger(budget=budget)
        sentinel = BudgetSentinel(ledger)
        stub = StubProvider(scripted_responses=scripted or ["ok"])
        return ProviderPipeline(stub, sentinel), stub, ledger, sentinel

    def test_passes_when_there_is_budget(self):
        pipe, stub, ledger, _ = self._pipeline(budget=10.0)
        resp = pipe.complete(make_request(cost=3.0))
        assert resp.text == "ok"
        assert ledger.spent_for(contract="C-1") == 3.0

    def test_consumption_is_taken_from_the_response_usage(self):
        """If the request estimates no cost, the real Usage is used."""
        pipe, stub, ledger, _ = self._pipeline(budget=100)
        req = ModelRequest(prompt="x" * 400, metadata={"contract_id": "C-1"})
        pipe.complete(req)
        spent = ledger.spent_for(contract="C-1")
        assert spent > 0  # stub tokens counted as consumption

    def test_brakes_when_the_budget_runs_out(self):
        pipe, stub, ledger, _ = self._pipeline(budget=5.0)
        # the first passes, the second exceeds
        pipe.complete(make_request(cost=3.0))
        with pytest.raises(BudgetExhausted) as exc:
            pipe.complete(make_request(cost=4.0))
        assert "C-1" in str(exc.value)

    def test_the_brake_does_not_invoke_the_provider(self):
        """Fail closed: the gate cuts before spending."""
        pipe, stub, ledger, _ = self._pipeline(budget=1.0)
        with pytest.raises(BudgetExhausted):
            pipe.complete(make_request(cost=5.0))
        assert stub.calls == []  # the provider was never invoked

    def test_no_resume_without_a_registered_extension(self):
        pipe, stub, ledger, sentinel = self._pipeline(budget=2.0)
        pipe.complete(make_request(cost=2.0))
        with pytest.raises(BudgetExhausted):
            pipe.complete(make_request(cost=1.0))
        # without an expansion, still braked
        with pytest.raises(BudgetExhausted):
            pipe.complete(make_request(cost=1.0))

    def test_the_signed_extension_resumes(self):
        pipe, stub, ledger, sentinel = self._pipeline(budget=2.0)
        pipe.complete(make_request(cost=2.0))
        with pytest.raises(BudgetExhausted):
            pipe.complete(make_request(cost=1.0))
        # signed expansion (approver + reason + contract fingerprint)
        ledger.extend(contract_id="C-1", extra=10.0, approved_by="supervisor",
                      reason="mas alcance", fingerprint="abc123")
        resp = pipe.complete(make_request(cost=5.0))
        assert resp.text == "ok"

    def test_the_extension_leaves_an_audited_record(self):
        ledger = BudgetLedger(budget=2.0)
        ledger.extend(contract_id="C-1", extra=10.0, approved_by="jefe",
                      reason="ampliacion", fingerprint="fp")
        ext = ledger.extensions("C-1")
        assert len(ext) == 1
        assert ext[0].approved_by == "jefe"
        assert ext[0].fingerprint == "fp"

    def test_independent_contracts_do_not_share_budget(self):
        pipe, stub, ledger, _ = self._pipeline(budget=3.0)
        pipe.complete(make_request(cost=3.0, contract_id="C-1"))
        # C-2 has its own budget
        resp = pipe.complete(make_request(cost=3.0, contract_id="C-2"))
        assert resp.text == "ok"
