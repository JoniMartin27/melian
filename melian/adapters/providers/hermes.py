"""HermesProvider — thin case of OpenAICompatProvider.

It was born as a full adapter; the OpenAI-compatible
dialect logic now lives in :class:`OpenAICompatProvider`.
This subclass only contributes identity: its registry name, its
own error (:class:`HermesProviderError`) and its support
evidence (canary against the real Hermes API).

Support declared with canary evidence : without
a passed canary, the status would be UNVERIFIED.
"""
from __future__ import annotations

from ..base import SupportStatus
from .openai_compat import OpenAICompatError, OpenAICompatProvider


class HermesProviderError(OpenAICompatError):
    """Hermes adapter error with an actionable message."""


class HermesProvider(OpenAICompatProvider):
    """Adapter for the Hermes models API (OpenAI-compatible).

    Configuration:
    - base_url: e.g. \\"https://<host>/v1\\"
    - api_key: provider credential (header only, never payload)
    - model: identifier of the model to use
    """

    name = "hermes"

    def __init__(self, base_url: str, api_key: str, model: str = "glm5.3",
                 transport=None):
        super().__init__(base_url=base_url, api_key=api_key, model=model,
                         transport=transport, name="hermes",
                         error_cls=HermesProviderError)

    def support_status(self) -> SupportStatus:
        return SupportStatus(
            status="SUPPORTED",
            evidence=(
                "parity canary run against the real API "
                "(scripts/canary_hermes.py, 2026-11-30): complete->ModelResponse, "
                "real usage >0, finish_reason mapping; contract suite in "
                "tests/adapters/test_hermes.py with a fake transport; from "
                "a thin subclass of OpenAICompatProvider"
            ),
        )
