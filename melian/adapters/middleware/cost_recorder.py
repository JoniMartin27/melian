"""CostRecorder: every pipeline call, accounted for.

Middleware that plugs real accounting into ANY existing pipeline:
it records in the :class:`CostLedger` every call with model,
provider and REAL tokens (the non-negotiable rule) and the cost
from the PriceBook (a transparent approximation).

It is a middleware with ``settle``: the pipeline invokes it after
each ``complete`` with request and response — that's where the
real tokens from the Usage and the metadata with the contract_id
live.
"""
from __future__ import annotations

from ..base import ModelRequest, ModelResponse
from ...core.costs import CostLedger, ModelCall


class CostRecorder:
    """Records every completed call in the CostLedger.

    Parameters
    ----------
    ledger
       The CostLedger (bus + pricebook already configured).
    model_override, provider_override
       Normally taken from the pipeline's provider (they don't
       arrive via ``complete``); the pipeline injects them if it
       knows them. Without an override they are read from
       request.metadata.
    """

    name = "cost-recorder"

    def __init__(self, ledger: CostLedger,
                 model: str = "", provider: str = ""):
        self._ledger = ledger
        self._model = model
        self._provider = provider

    def pre(self, request: ModelRequest) -> ModelRequest:
        return request

    def post(self, response: ModelResponse) -> ModelResponse:
        return response

    def settle(self, request: ModelRequest,
               response: ModelResponse) -> None:
        contract_id = str(request.metadata.get("contract_id", "-"))
        self._ledger.record(ModelCall(
            model=self._model
                 or str(request.metadata.get("model", "unknown")),
            provider=self._provider or "pipeline",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            contract_id=contract_id))
