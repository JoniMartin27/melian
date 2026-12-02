"""Contract suite: every adapter must pass THIS suite.

Parameterized per provider: when you add a new adapter, add it to
PROVIDERS and it must pass these same tests. If it fails, it does not
meet the contract and cannot be registered.
"""
import pytest

from melian.adapters.base import (
    Capabilities,
    FinishReason,
    IModelProvider,
    ModelRequest,
    ModelResponse,
    SupportStatus,
    Usage,
)
from melian.adapters.providers.hermes import HermesProvider
from melian.adapters.providers.stub import StubProvider


def _fake_transport(url, payload, api_key):
    return {
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


# Adapters under test: stub + the first real adapter (Hermes,
# with a fake transport for CI without network; the real canary
# lives in scripts/canary_hermes.py).
PROVIDERS = [
    lambda: StubProvider(),
    lambda: HermesProvider(
        base_url="http://ci-fake/v1", api_key="ci",
        model="ci-model", transport=_fake_transport,
    ),
]


@pytest.mark.parametrize("make_provider", PROVIDERS)
class TestContract:
    """Common contract that every IModelProvider must satisfy."""

    def test_is_imodelprovider(self, make_provider):
        p = make_provider()
        assert isinstance(p, IModelProvider)

    def test_has_name(self, make_provider):
        assert make_provider().name

    def test_complete_returns_modelresponse(self, make_provider):
        r = make_provider().complete(ModelRequest(prompt="hola"))
        assert isinstance(r, ModelResponse)
        assert isinstance(r.text, str) and r.text
        assert isinstance(r.usage, Usage)
        assert r.finish_reason in list(FinishReason)

    def test_capabilities_shape(self, make_provider):
        caps = make_provider().capabilities()
        assert isinstance(caps, Capabilities)
        assert caps.context_window > 0
        assert isinstance(caps.streaming, bool)
        assert isinstance(caps.tool_calling, bool)

    def test_stream_yields_text(self, make_provider):
        chunks = list(make_provider().stream(ModelRequest(prompt="hola")))
        assert chunks and all(isinstance(c, str) for c in chunks)

    def test_count_tokens_positive(self, make_provider):
        assert make_provider().count_tokens("hola mundo") >= 1

    def test_support_status_declared(self, make_provider):
        """the adapter declares its support state with evidence."""
        s = make_provider().support_status()
        assert isinstance(s, SupportStatus)
        assert s.status in ("SUPPORTED", "DEGRADED_SAFE", "UNVERIFIED")
        # DEGRADED_SAFE must declare the ceiling: what it does NOT support
        if s.status == "DEGRADED_SAFE":
            assert s.limitations, "DEGRADED_SAFE exige limitaciones declaradas"
        assert s.evidence, "el estado debe respaldarse con evidencia (canary/ensayo)"


class TestContractRequest:
    """The contract data model is stable and safe."""

    def test_request_is_frozen(self):
        req = ModelRequest(prompt="x")
        with pytest.raises(Exception):
            req.prompt = "y"

    def test_usage_defaults(self):
        u = Usage()
        assert u.input_tokens == 0 and u.output_tokens == 0 and u.cost == 0.0
