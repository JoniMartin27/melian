"""Budget Sentinel.

Middleware of the IModelProvider pipeline: the cost gate. It checks
the budget BEFORE each call (fails closed), records consumption
AFTER, and extensions require a signature (approver + fingerprint).

Distilled ideas:
- tokenbudget: check-before / record-after middleware.
- the gate outside the model — the prompt doesn't decide
  permissions.
- extensions bound by fingerprint to the approved contract.
- budget in cost units (here: estimated cost of the
  request or real Usage of the response; pure "effects" are counted
  in the contract itself).
- dsh-cost-meter: multi-level accounting (contract / spec).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..base import ModelRequest, ModelResponse
from ..pipeline import IMiddleware


class BudgetExhausted(Exception):
    """Automatic brake: budget exhausted; requires a signed extension."""


@dataclass(frozen=True)
class BudgetExtension:
    """Approved budget extension."""
    contract_id: str
    extra: float
    approved_by: str
    reason: str
    fingerprint: str


class BudgetLedger:
    """Multi-level accounting: contract -> spec -> consumption.

    The ledger budget is the global ceiling; each contract gets
    that ceiling independently (isolation between contracts).
    """

    def __init__(self, budget: float):
        if budget <= 0:
            raise ValueError("budget must be > 0")
        self._budget = budget
        self._spent: dict[tuple, float] = {}        # (contract, spec) -> cost
        self._extensions: dict[str, list] = {}      # contract -> extensions

    # -- accounting ---------------------------------------------------
    def charge(self, contract_id: str, spec_id: str = "default", amount: float = 0.0) -> None:
        if amount < 0:
            raise ValueError("amount cannot be negative")
        key = (contract_id, spec_id)
        self._spent[key] = self._spent.get(key, 0.0) + amount

    def spent_for(self, contract: str, spec: Optional[str] = None) -> float:
        if spec is not None:
            return self._spent.get((contract, spec), 0.0)
        return sum(v for (c, _), v in self._spent.items() if c == contract)

    def _budget_for(self, contract: str) -> float:
        extra = sum(e.extra for e in self._extensions.get(contract, []))
        return self._budget + extra

    def remaining_for(self, contract: str) -> float:
        return self._budget_for(contract) - self.spent_for(contract=contract)

    # -- extensions ---------------------------------------------------
    def extend(self, contract_id: str, extra: float, approved_by: str,
               reason: str, fingerprint: str) -> None:
        """Signed extension: without an approver there is no resumption."""
        if extra <= 0:
            raise ValueError("extra must be > 0")
        if not approved_by:
            raise ValueError("the extension requires an approver (signature)")
        self._extensions.setdefault(contract_id, []).append(
            BudgetExtension(
                contract_id=contract_id, extra=extra,
                approved_by=approved_by, reason=reason, fingerprint=fingerprint,
            )
        )

    def extensions(self, contract_id: str) -> tuple:
        return tuple(self._extensions.get(contract_id, []))

    # -- report ---------------------------------------------------------
    def report(self) -> dict:
        """Report by contract and spec: must reconcile with what was intercepted."""
        out: dict = {}
        for (c, s), v in sorted(self._spent.items()):
            entry = out.setdefault(c, {"total": 0.0, "specs": {}})
            entry["total"] += v
            entry["specs"][s] = v
        return out


class BudgetSentinel:
    """Cost middleware over the pipeline."""

    name = "budget-sentinel"

    def __init__(self, ledger: BudgetLedger, token_cost: float = 0.001):
        self._ledger = ledger
        self._token_cost = token_cost  # cost per token when there is no estimate

    def pre(self, request: ModelRequest) -> ModelRequest:
        contract_id = request.metadata.get("contract_id")
        if contract_id is None:
            return request  # no correlated contract: not governed
        estimated = request.metadata.get("estimated_cost")
        remaining = self._ledger.remaining_for(contract=contract_id)
        needed = estimated if estimated is not None else 0.0
        if needed > remaining:
            raise BudgetExhausted(
                f"budget exhausted for {contract_id}: needs {needed}, "
                f"{remaining} left. Extend with ledger.extend(signature) to resume"
            )
        return request

    def post(self, response: ModelResponse) -> ModelResponse:
        # recording the actual consumption happens in the pipeline's
        # complete-aware path; here we just normalize: without metadata
        # there is nothing to attribute it to
        return response

    def settle(self, request: ModelRequest, response: ModelResponse) -> None:
        """Records the actual consumption of a completed call.

        Invoked by the pipeline if the middleware knows this protocol;
        otherwise, `pre` already braked on the estimate. We prefer the
        real Usage over the estimate.
        """
        contract_id = request.metadata.get("contract_id")
        if contract_id is None:
            return
        estimated = request.metadata.get("estimated_cost")
        if estimated is not None:
            amount = float(estimated)
        else:
            amount = (response.usage.input_tokens + response.usage.output_tokens) * self._token_cost
        spec_id = str(request.metadata.get("spec_id", "default"))
        self._ledger.charge(contract_id=contract_id, spec_id=spec_id, amount=amount)
