"""Provider registry: discovery by name.

Enables provider selection from declarative configuration and
adapters that differ by provider or by API dialect.
"""
from __future__ import annotations

from typing import Type

from .base import IModelProvider
from .providers.hermes import HermesProvider
from .providers.stub import StubProvider

_REGISTRY: dict[str, Type[IModelProvider]] = {
    StubProvider.name: StubProvider,
    HermesProvider.name: HermesProvider,
}


def register(provider_cls: Type[IModelProvider]) -> Type[IModelProvider]:
    """Decorator: @register on the adapter class makes it available."""
    _REGISTRY[provider_cls.name] = provider_cls
    return provider_cls


def get_provider(name: str) -> IModelProvider:
    try:
        return _REGISTRY[name]()
    except KeyError:
        known = ", ".join(sorted(_REGISTRY))
        raise ValueError(
            f"Provider '{name}' not registered. Available: {known}"
        )


def available() -> list[str]:
    return sorted(_REGISTRY)


class ProviderRegistry:
    """Per-instance registry with FACTORIES.

    The class registry (``register``/``get_provider``) resolves
    adapters; factories resolve CONFIGURATION: creating a
    provider with model/api_key/base_url chosen at runtime, without
    user code importing classes. Per-contract model selection
    = one configuration entry.
    """

    def __init__(self):
        self._factories: dict[str, callable] = {}

    def register_factory(self, name: str, factory: callable) -> None:
        """Registers ``factory(**kwargs) -> IModelProvider``."""
        self._factories[name] = factory

    def create(self, name: str, **kwargs) -> "IModelProvider":
        """Creates the provider ``name`` with the given configuration."""
        if name not in self._factories:
            conocidas = ", ".join(sorted(self._factories)) or "(none)"
            raise ValueError(
                f"provider/factory '{name}' unknown. "
                f"Registered: {conocidas}"
            )
        return self._factories[name](**kwargs)

    def known(self) -> list[str]:
        return sorted(self._factories)


def default_registry() -> ProviderRegistry:
    """Registry with the harness's standard factories.

    ``openai-compat`` covers any endpoint/model of the dialect
    (model as configuration); ``hermes`` is the tuned case.
    """
    from .providers.openai_compat import OpenAICompatProvider

    reg = ProviderRegistry()
    reg.register_factory(
        "openai-compat",
        lambda model="glm5.3", base_url="https://api.your-endpoint.example/v1",
               api_key="", **kw: OpenAICompatProvider(
            base_url=base_url, api_key=api_key, model=model, **kw))
    reg.register_factory(
        "stub",
        lambda **kw: __import__(
            "src.adapters.providers.stub", fromlist=["StubProvider"]
        ).StubProvider(**kw))
    return reg
