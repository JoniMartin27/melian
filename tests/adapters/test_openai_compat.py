"""Tests for the generic OpenAICompatProvider.

HermesProvider was born tied to one case. Generalization: a single
OpenAI-compatible adapter for ANY model/endpoint speaking that
dialect, with the model chosen by configuration — real R8:
switching models touches no code.
"""
from pathlib import Path

import pytest

from melian.adapters.base import FinishReason, ModelRequest, Usage
from melian.adapters.providers.hermes import HermesProvider
from melian.adapters.providers.openai_compat import (
    OpenAICompatProvider,
    OpenAICompatError,
)


def fake_transport(respuesta: dict):
    """Fake transport: captures the payload and returns the answer."""
    llamadas = []
    def _t(url, payload, api_key):
        llamadas.append({"url": url, "payload": payload, "key": api_key})
        return respuesta
    return _t, llamadas


OK = {
    "choices": [{"message": {"content": "hola"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
}


class TestGeneralization:
    def test_generic_provider_speaks_the_dialect(self):
        t, llamadas = fake_transport(OK)
        p = OpenAICompatProvider(
            base_url="https://api.ejemplo.com/v1",
            api_key="sk-x", model="mi-modelo", transport=t)
        r = p.complete(ModelRequest(prompt="ping"))
        assert r.text == "hola"
        assert r.finish_reason == FinishReason.STOP
        assert r.usage == Usage(input_tokens=10, output_tokens=5, cost=0.0)
        # the payload carries the chosen model
        assert llamadas[0]["payload"]["model"] == "mi-modelo"
        # and the key only in the header (never in the payload)
        assert "sk-x" not in str(llamadas[0]["payload"])

    def test_same_adapter_different_models(self):
        """R8 in the flesh: same code, different model per instance."""
        for modelo in ("glm5.3", "deepseek-v4", "qwen4-max",
                       "kimi-k3.1-pro", "glm5.3-flash"):
            t, llamadas = fake_transport(OK)
            p = OpenAICompatProvider(
                base_url="https://api.your-endpoint.example/v1",
                api_key="k", model=modelo, transport=t)
            p.complete(ModelRequest(prompt="x"))
            assert llamadas[0]["payload"]["model"] == modelo

    def test_endpoint_url_is_composed(self):
        t, llamadas = fake_transport(OK)
        p = OpenAICompatProvider(base_url="https://a.com/v1/",
                                 api_key="k", model="m", transport=t)
        p.complete(ModelRequest(prompt="x"))
        assert llamadas[0]["url"] == "https://a.com/v1/chat/completions"

    def test_errors_with_actionable_messages(self):
        def t_mal(url, payload, key):
            return {"sin": "choices"}
        p = OpenAICompatProvider(base_url="https://a.com/v1", api_key="k",
                                 model="m", transport=t_mal)
        with pytest.raises(OpenAICompatError, match="malformed"):
            p.complete(ModelRequest(prompt="x"))

    def test_optional_parameters_travel(self):
        t, llamadas = fake_transport(OK)
        p = OpenAICompatProvider(base_url="https://a.com/v1", api_key="k",
                                 model="m", transport=t)
        p.complete(ModelRequest(prompt="x", system="s", max_tokens=64,
                                temperature=0.2))
        pl = llamadas[0]["payload"]
        assert pl["max_tokens"] == 64
        assert pl["temperature"] == 0.2
        assert pl["messages"][0] == {"role": "system", "content": "s"}

    def test_incomplete_configuration_rejected(self):
        with pytest.raises(OpenAICompatError, match="required"):
            OpenAICompatProvider(base_url="", api_key="k", model="m")
        with pytest.raises(OpenAICompatError, match="required"):
            OpenAICompatProvider(base_url="https://a.com/v1", api_key="", model="m")


class TestHermesAsThinSubclass:
    def test_hermes_is_openai_compat(self):
        t, _ = fake_transport(OK)
        p = HermesProvider(base_url="https://api.your-endpoint.example/v1",
                           api_key="k", model="glm5.3", transport=t)
        assert isinstance(p, OpenAICompatProvider)
        assert p.name == "hermes"

    def test_hermes_without_duplicating_logic(self):
        """The subclass does not reimplement complete: the transport
        reaches the generic code."""
        t, llamadas = fake_transport(OK)
        p = HermesProvider(base_url="https://x/v1", api_key="k",
                           transport=t)
        p.complete(ModelRequest(prompt="x"))
        assert llamadas[0]["url"] == "https://x/v1/chat/completions"

    def test_the_generic_name_is_configurable(self):
        t, _ = fake_transport(OK)
        p = OpenAICompatProvider(base_url="https://a/v1", api_key="k",
                                 model="m", transport=t, name="mi-marca")
        assert p.name == "mi-marca"


class TestRegistrySelection:
    def test_the_registry_resolves_by_model_name(self):
        """Declarative selection: 'give me a provider for X' without
        importing classes in user code."""
        from melian.adapters.registry import ProviderRegistry
        t, _ = fake_transport(OK)
        reg = ProviderRegistry()
        reg.register_factory(
            "openai-compat",
            lambda model="glm5.3", **kw: OpenAICompatProvider(
                base_url=kw.get("base_url", "https://api.your-endpoint.example/v1"),
                api_key=kw["api_key"], model=model, transport=t))
        p = reg.create("openai-compat", model="qwen4-max",
                       api_key="k")
        assert isinstance(p, OpenAICompatProvider)

    def test_unknown_factory_clear_message(self):
        from melian.adapters.registry import ProviderRegistry
        reg = ProviderRegistry()
        with pytest.raises(Exception, match="openai-compat|unknown"):
            reg.create("no-existe", api_key="k")
