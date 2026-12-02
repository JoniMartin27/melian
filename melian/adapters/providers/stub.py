"""Stub provider: pre-recorded, deterministic responses .

Makes it possible to test the whole harness (contracts, execution,
sentinel) without network or cost. Mandatory in CI. Records every
call it receives so tests can verify pipeline behavior.
"""
from __future__ import annotations

from collections import deque

from ..base import (
    Capabilities,
    FinishReason,
    IModelProvider,
    ModelRequest,
    ModelResponse,
    SupportStatus,
    Usage,
)


class StubProvider(IModelProvider):
    name = "stub"

    def __init__(self, scripted_responses: list[str] | None = None):
        self._scripted = deque(scripted_responses or ["stub-ok"])
        self.calls: list[ModelRequest] = []  # for test assertions

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        if len(self._scripted) > 1:
            text = self._scripted.popleft()
        elif self._scripted:
            text = self._scripted[0]
        else:
            text = "stub-empty"
        usage = Usage(
            input_tokens=self.count_tokens(request.prompt),
            output_tokens=self.count_tokens(text),
            cost=0.0,
        )
        return ModelResponse(
            text=text, finish_reason=FinishReason.STOP, usage=usage
        )

    def capabilities(self) -> Capabilities:
        return Capabilities(streaming=True, tool_calling=False, context_window=100_000)

    def support_status(self) -> SupportStatus:
        return SupportStatus(
            status="SUPPORTED",
            evidence="deterministic by construction; contract suite in tests/adapters/test_contract.py",
        )
