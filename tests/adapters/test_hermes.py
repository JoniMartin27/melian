"""Tests for HermesProvider — the first real adapter.

The HTTP transport is injectable: the tests use a fake one (CI
without network or keys); the real canary (scripts/canary_hermes.py)
uses the real one against the API.
"""
import pytest

from melian.adapters.base import (
    Capabilities,
    FinishReason,
    ModelRequest,
    ModelResponse,
    SupportStatus,
    Usage,
)
from melian.adapters.providers.hermes import HermesProvider, HermesProviderError


def fake_transport(response=None):
    """Fake transport that records what is sent to it."""
    captured = {}

    def _post(url, payload, api_key):
        captured["url"] = url
        captured["payload"] = payload
        captured["api_key"] = api_key
        if isinstance(response, Exception):
            raise response
        return response or {
            "choices": [{"message": {"content": "respuesta del modelo"},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8},
        }

    _post.captured = captured
    return _post


def make_provider(resp=None) -> tuple:
    t = fake_transport(resp)
    p = HermesProvider(
        base_url="https://api.example/v1",
        api_key="test-key",
        model="test-model",
        transport=t,
    )
    return p, t


class TestRequestFormat:
    def test_calls_chat_completions_with_bearer(self):
        p, t = make_provider()
        p.complete(ModelRequest(prompt="hola"))
        assert t.captured["url"] == "https://api.example/v1/chat/completions"
        assert t.captured["api_key"] == "test-key"

    def test_the_payload_is_openai_compatible(self):
        p, t = make_provider()
        p.complete(ModelRequest(prompt="hola", system="se conciso"))
        payload = t.captured["payload"]
        assert payload["model"] == "test-model"
        messages = payload["messages"]
        assert messages[0] == {"role": "system", "content": "se conciso"}
        assert messages[1] == {"role": "user", "content": "hola"}

    def test_optional_parameters_are_sent(self):
        p, t = make_provider()
        p.complete(ModelRequest(prompt="x", max_tokens=50, temperature=0.2))
        assert t.captured["payload"]["max_tokens"] == 50
        assert t.captured["payload"]["temperature"] == 0.2

    def test_without_system_no_system_message_sent(self):
        p, t = make_provider()
        p.complete(ModelRequest(prompt="x"))
        roles = [m["role"] for m in t.captured["payload"]["messages"]]
        assert roles == ["user"]


class TestResponseMapping:
    def test_response_to_modelresponse(self):
        p, _ = make_provider()
        r = p.complete(ModelRequest(prompt="x"))
        assert isinstance(r, ModelResponse)
        assert r.text == "respuesta del modelo"
        assert r.finish_reason is FinishReason.STOP
        assert r.usage.input_tokens == 12
        assert r.usage.output_tokens == 8

    def test_finish_reason_length_is_mapped(self):
        p, _ = make_provider({
            "choices": [{"message": {"content": "cor..."}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2},
        })
        assert p.complete(ModelRequest(prompt="x")).finish_reason is FinishReason.LENGTH

    def test_malformed_response_is_a_clear_error(self):
        p, _ = make_provider({"choices": []})
        with pytest.raises(HermesProviderError, match="malformed"):
            p.complete(ModelRequest(prompt="x"))

    def test_network_error_propagates_as_provider_error(self):
        p, _ = make_provider(RuntimeError("connection refused"))
        with pytest.raises(HermesProviderError, match="connection refused"):
            p.complete(ModelRequest(prompt="x"))


class TestAdapterContract:
    """HermesProvider satisfies the F1 contract suite."""

    def test_capabilities(self):
        p, _ = make_provider()
        caps = p.capabilities()
        assert isinstance(caps, Capabilities)
        assert caps.streaming is False
        assert caps.tool_calling is False
        assert caps.context_window > 0

    def test_support_status_with_evidence(self):
        p, _ = make_provider()
        s = p.support_status()
        assert isinstance(s, SupportStatus)
        assert s.status in ("SUPPORTED", "DEGRADED_SAFE", "UNVERIFIED")
        assert s.evidence

    def test_count_tokens_estimate(self):
        p, _ = make_provider()
        assert p.count_tokens("hola mundo") >= 1

    def test_the_key_never_appears_in_any_visible_payload(self):
        """The key goes only in the transport header, never in the payload."""
        p, t = make_provider()
        p.complete(ModelRequest(prompt="x"))
        assert "test-key" not in str(t.captured["payload"])
