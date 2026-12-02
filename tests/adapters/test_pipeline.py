"""Tests for the middleware pipeline.

Pattern of extension points where Budget Sentinel  and frugal
mode will live.
"""
import pytest

from melian.adapters.base import FinishReason, ModelRequest, ModelResponse, Usage
from melian.adapters.pipeline import PassthroughMiddleware, ProviderPipeline
from melian.adapters.providers.stub import StubProvider


class RecorderMiddleware:
    """Test middleware: transforms and records step order."""

    name = "recorder"

    def __init__(self):
        self.calls = []

    def pre(self, request):
        self.calls.append("pre")
        return ModelRequest(
            prompt=request.prompt.upper(),
            system=request.system,
            history=request.history,
            metadata=dict(request.metadata, seen_by="recorder"),
        )

    def post(self, response):
        self.calls.append("post")
        return ModelResponse(
            text=response.text + "!",
            finish_reason=response.finish_reason,
            usage=response.usage,
        )


class RejectingMiddleware:
    """Middleware that rejects in pre (future policy gate)."""

    name = "rejector"

    def pre(self, request):
        raise PermissionError("denegado por politica de prueba")

    def post(self, response):
        return response


def test_pipeline_order_pre_then_post():
    rec = RecorderMiddleware()
    stub = StubProvider(scripted_responses=["ok"])
    pipe = ProviderPipeline(stub, rec)
    resp = pipe.complete(ModelRequest(prompt="hola"))
    assert rec.calls == ["pre", "post"]
    # pre transforms before reaching the provider
    assert stub.calls[0].prompt == "HOLA"
    # post transforms the response on the way back
    assert resp.text == "ok!"


def test_pipeline_multiple_middleware_executes_nested():
    rec1, rec2 = RecorderMiddleware(), RecorderMiddleware()
    stub = StubProvider(scripted_responses=["ok"])
    pipe = ProviderPipeline(stub, rec1, rec2)
    resp = pipe.complete(ModelRequest(prompt="hola"))
    # pre in declaration order; post in reverse order (close to the
    # provider -> far), like onion layers
    assert rec1.calls == ["pre", "post"] and rec2.calls == ["pre", "post"]
    assert resp.text == "ok!!"


def test_pipeline_passthrough_no_changes():
    stub = StubProvider(scripted_responses=["ok"])
    pipe = ProviderPipeline(stub, PassthroughMiddleware())
    resp = pipe.complete(ModelRequest(prompt="hola"))
    assert resp.text == "ok"
    assert stub.calls[0].prompt == "hola"


def test_pipeline_rejection_in_pre_propagates():
    """The gate (middleware) can veto the call: fail closed."""
    stub = StubProvider(scripted_responses=["ok"])
    pipe = ProviderPipeline(stub, RejectingMiddleware())
    with pytest.raises(PermissionError):
        pipe.complete(ModelRequest(prompt="hola"))
    # the provider was never invoked
    assert stub.calls == []


def test_pipeline_delegates_name_capabilities_support():
    stub = StubProvider()
    pipe = ProviderPipeline(stub, PassthroughMiddleware())
    assert pipe.name == "stub"
    assert pipe.capabilities() == stub.capabilities()
    assert pipe.support_status() == stub.support_status()


def test_pipeline_stream_uses_provider_stream():
    stub = StubProvider(scripted_responses=["chunked"])
    pipe = ProviderPipeline(stub, PassthroughMiddleware())
    chunks = list(pipe.stream(ModelRequest(prompt="x")))
    assert chunks == ["chunked"]
