"""Tests for IDecisionProvider and the cascade.

With a fake pipeline: CI without network. The real CALIBRATION of the
judge and the real savings of the cascade are measured in experiments/
against the API — these tests pin down the interface contract.
"""
import pytest

from melian.adapters.base import ModelRequest, ModelResponse, Usage
from melian.adapters.decisions.providers import (
    CascadeDecisionProvider,
    LLMDecisionProvider,
)
from melian.adapters.pipeline import ProviderPipeline
from melian.core.decisions import Decision


class FakeProvider:
    """Returns the agreed answer; records what it is asked."""

    name = "fake"

    def __init__(self, respuesta: str):
        self.respuesta = respuesta
        self.calls = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        return ModelResponse(text=self.respuesta,
                             usage=Usage(input_tokens=10,
                                         output_tokens=5),
                             raw={})

    def capabilities(self):
        from melian.adapters.base import Capabilities
        return Capabilities()

    def support_status(self):
        from melian.adapters.base import SupportStatus
        return SupportStatus(status="SUPPORTED", evidence="fake")


class TestLLMDecisionProvider:
    def test_choose_parses_probabilities(self):
        p = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider(
                '{"probabilities": {"DIVIDE": 0.8, "ATOMIC": 0.2}}')))
        d = p.choose("tarea: feature grande", "¿se divide?",
                     ["DIVIDE", "ATOMIC"])
        assert d.answer == "DIVIDE"
        assert d.confidence == pytest.approx(0.8)
        assert d.probabilities["ATOMIC"] == pytest.approx(0.2)

    def test_bool_returns_yes_or_no(self):
        p = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider(
                '{"probabilities": {"YES": 0.9, "NO": 0.1}}')))
        d = p.bool("loop detectado 5 veces", "¿es deriva?")
        assert d.answer == "YES"
        assert d.confidence == pytest.approx(0.9)

    def test_garbage_response_splits_uniformly(self):
        """No parseable JSON: it decides nothing (confidence = uniform)."""
        p = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider("no entiendo")))
        d = p.choose("x", "y", ["A", "B"])
        assert d.confidence == pytest.approx(0.5)

    def test_invented_option_does_not_appear(self):
        """The judge can only answer from the given options."""
        p = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider(
                '{"probabilities": {"OPCION_INVENTADA": 1.0}}')))
        d = p.choose("x", "y", ["A", "B"])
        assert d.answer in ("A", "B")   # nunca algo fuera

    def test_probabilities_are_normalized(self):
        p = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider(
                '{"probabilities": {"A": 2.0, "B": 2.0}}')))
        d = p.choose("x", "y", ["A", "B"])
        assert sum(d.probabilities.values()) == pytest.approx(1.0)


class TestCascade:
    def _judges(self, cheap_text, exp_text):
        cheap = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider(cheap_text)),
            judge_name="cheap")
        expensive = LLMDecisionProvider(
            pipeline=ProviderPipeline(FakeProvider(exp_text)),
            judge_name="expensive")
        return cheap, expensive

    def test_high_confidence_does_not_escalate(self):
        cheap, expensive = self._judges(
            '{"probabilities": {"YES": 0.95, "NO": 0.05}}',
            '{"probabilities": {"YES": 0.6, "NO": 0.4}}')
        casc = CascadeDecisionProvider(cheap, expensive, threshold=0.9)
        d = casc.bool("x", "y")
        assert d.decided_by == "cheap"
        assert casc.escalations == 0

    def test_low_confidence_escalates_to_expensive(self):
        cheap, expensive = self._judges(
            '{"probabilities": {"A": 0.6, "B": 0.4}}',
            '{"probabilities": {"A": 0.7, "B": 0.3}}')
        casc = CascadeDecisionProvider(cheap, expensive, threshold=0.9)
        d = casc.choose("x", "y", ["A", "B"])
        assert d.decided_by == "expensive"
        assert casc.escalations == 1

    def test_the_escalated_decision_is_the_expensive_one(self):
        cheap, expensive = self._judges(
            '{"probabilities": {"A": 0.55, "B": 0.45}}',
            '{"probabilities": {"A": 0.2, "B": 0.8}}')
        casc = CascadeDecisionProvider(cheap, expensive, threshold=0.9)
        d = casc.choose("x", "y", ["A", "B"])
        assert d.answer == "B"          # the expensive one contradicts the cheap one

    def test_invalid_threshold_is_rejected(self):
        cheap, expensive = self._judges("{}", "{}")
        with pytest.raises(ValueError):
            CascadeDecisionProvider(cheap, expensive, threshold=0.3)

    def test_escalation_telemetry(self):
        cheap, expensive = self._judges(
            '{"probabilities": {"A": 0.6, "B": 0.4}}', "{}")
        casc = CascadeDecisionProvider(cheap, expensive, threshold=0.9)
        casc.choose("x", "y", ["A", "B"])
        casc.choose("x", "y", ["A", "B"])
        assert casc.total_calls == 2
        assert casc.escalations == 2
