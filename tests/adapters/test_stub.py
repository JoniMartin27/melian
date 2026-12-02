"""Tests for StubProvider: determinism and observability for CI."""
from melian.adapters.base import FinishReason, ModelRequest
from melian.adapters.providers.stub import StubProvider


def test_stub_returns_scripted_responses_in_order():
    stub = StubProvider(scripted_responses=["uno", "dos"])
    assert stub.complete(ModelRequest(prompt="q")).text == "uno"
    assert stub.complete(ModelRequest(prompt="q")).text == "dos"


def test_stub_repeats_last_response_when_exhausted():
    stub = StubProvider(scripted_responses=["solo"])
    stub.complete(ModelRequest(prompt="q"))
    assert stub.complete(ModelRequest(prompt="q")).text == "solo"


def test_stub_default_response():
    assert StubProvider().complete(ModelRequest(prompt="q")).text == "stub-ok"


def test_stub_records_calls_for_assertions():
    stub = StubProvider()
    stub.complete(ModelRequest(prompt="a", metadata={"contract_id": "C-1"}))
    stub.complete(ModelRequest(prompt="b"))
    assert len(stub.calls) == 2
    assert stub.calls[0].prompt == "a"
    assert stub.calls[0].metadata["contract_id"] == "C-1"


def test_stub_reports_usage():
    stub = StubProvider(scripted_responses=["respuesta larga del stub"])
    r = stub.complete(ModelRequest(prompt="pregunta del test"))
    assert r.usage.input_tokens > 0
    assert r.usage.output_tokens > 0
    assert r.usage.cost == 0.0  # el stub no cuesta


def test_stub_finish_reason_stop():
    r = StubProvider().complete(ModelRequest(prompt="q"))
    assert r.finish_reason == FinishReason.STOP
