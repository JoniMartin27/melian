"""Middleware pipeline over IModelProvider.

Extension point where the policy engine, Budget Sentinel, and
frugal mode will slot in without touching either the core
or the adapters.
"""
from __future__ import annotations

from typing import Protocol

from .base import (
    Capabilities,
    IModelProvider,
    ModelRequest,
    ModelResponse,
    SupportStatus,
)


class IMiddleware(Protocol):
    """A middleware transforms the request before (pre) and/or the
    response after (post) it reaches the provider.

    A middleware that wants to VETO the call raises in `pre` (a gate
    that fails closed): the provider is never invoked.
    """

    name: str

    def pre(self, request: ModelRequest) -> ModelRequest:
        ...

    def post(self, response: ModelResponse) -> ModelResponse:
        ...


class PassthroughMiddleware:
    """Null middleware: test base and minimal example."""

    name = "passthrough"

    def pre(self, request: ModelRequest) -> ModelRequest:
        return request

    def post(self, response: ModelResponse) -> ModelResponse:
        return response


class ProviderPipeline(IModelProvider):
    """Chains middlewares around a provider.

    request -> m1.pre -> m2.pre -> ... -> provider.complete
    response <- ... <- m2.post <- m1.post   (reverse order, layers)
    """

    def __init__(self, provider: IModelProvider, *middlewares: IMiddleware):
        self._provider = provider
        self._middlewares = middlewares

    @property
    def name(self) -> str:
        return self._provider.name

    def complete(self, request: ModelRequest) -> ModelResponse:
        for mw in self._middlewares:
            request = mw.pre(request)
        response = self._provider.complete(request)
        for mw in reversed(self._middlewares):
            response = mw.post(response)
        # settlement: middlewares with accounting (e.g. the Sentinel)
        # record the actual consumption of the completed call
        for mw in self._middlewares:
            settle = getattr(mw, "settle", None)
            if callable(settle):
                settle(request, response)
        return response

    def stream(self, request: ModelRequest):
        for mw in self._middlewares:
            request = mw.pre(request)
        yield from self._provider.stream(request)

    def capabilities(self) -> Capabilities:
        return self._provider.capabilities()

    def support_status(self) -> SupportStatus:
        return self._provider.support_status()
