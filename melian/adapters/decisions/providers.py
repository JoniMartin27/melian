"""LLMDecisionProvider + CascadeDecisionProvider.

LLMDecisionProvider dresses ANY IModelProvider as a judge: it asks
it closed questions and parses a JSON response with the
probabilities. It is the implementation that can be TESTED today
against the real API — and the one that measures whether the
cascade improves anything.

CascadeDecisionProvider: the cheap judge decides; if its confidence
doesn't reach the threshold, the expensive one takes over. The cost
of each level is accounted with the CostLedger — the experiment
measures accuracy AND cost, not just one.
"""
from __future__ import annotations

import json
import re
from typing import Optional, Sequence

from ...core.decisions import Decision, IDecisionProvider
from ..base import ModelRequest
from ..pipeline import ProviderPipeline


class LLMDecisionProvider(IDecisionProvider):
    """An IModelProvider (or pipeline) as a typed judge.

    It asks in closed JSON and parses the probabilities. The
    confidence is self-reported — measure its calibration in
    experiments/ before trusting it in a cascade.
    """

    def __init__(self, pipeline: ProviderPipeline,
                 judge_name: str = "llm-judge",
                 temperature: Optional[float] = 0.0):
        self._pipeline = pipeline
        self.name = judge_name
        self._temperature = temperature

    def _ask(self, state: str, question: str,
             options: Sequence[str]) -> Decision:
        opts = json.dumps(list(options), ensure_ascii=False)
        respuesta = self._pipeline.complete(ModelRequest(
            system=(
                "You are a decision judge. Reply with ONLY a JSON object "
                "with the key 'probabilities': an object whose keys are "
                "EXACTLY the given options and whose values sum to 1.0 "
                "(the probability of each option). No markdown, no "
                "explanations, just the JSON."),
            prompt=(f"State:\n{state}\n\nQuestion: {question}\n"
                    f"Options: {opts}\n\nJSON:"),
            temperature=self._temperature,
            max_tokens=200))
        probs = self._parse(respuesta.text, options)
        elegida = max(probs, key=probs.get)
        return Decision(answer=elegida, probabilities=probs,
                        decided_by=self.name)

    @staticmethod
    def _parse(texto: str, options: Sequence[str]) -> dict:
        """Tolerant parsing; invalid options -> 0.0."""
        probs = {o: 0.0 for o in options}
        m = re.search(r"\{.*\}", texto, re.S)
        if not m:
            # no JSON: uniform split (don't decide based on this)
            return {o: 1.0 / max(1, len(options)) for o in options}
        try:
            datos = json.loads(m.group(0))
        except json.JSONDecodeError:
            return {o: 1.0 / max(1, len(options)) for o in options}
        crudo = datos.get("probabilities", datos) if isinstance(
            datos, dict) else {}
        # match keys tolerantly on exact spaces/accents
        for o in options:
            for k, v in crudo.items():
                if str(k).strip() == o or o in str(k):
                    try:
                        probs[o] = max(0.0, float(v))
                    except (TypeError, ValueError):
                        pass
                    break
        total = sum(probs.values())
        if total <= 0:
            return {o: 1.0 / max(1, len(options)) for o in options}
        return {o: v / total for o, v in probs.items()}

    def choose(self, state: str, question: str,
               options: Sequence[str]) -> Decision:
        return self._ask(state, question, options)

    def bool(self, state: str, question: str) -> Decision:
        return self._ask(state, question, ["YES", "NO"])


class CascadeDecisionProvider(IDecisionProvider):
    """Cheap judge first; the expensive one takes over if confidence
    falls short.

    Escalation is NOT presumed good: the threshold is a
    parameter and experiments/ measure it (accuracy vs cost). If
    the cheap judge already always gets it right with high
    confidence, the cascade is pure savings; if its
    self-reported confidence doesn't discriminate, the cascade
    costs without gaining — the numbers will tell.
    """

    name = "cascade"

    def __init__(self, cheap: LLMDecisionProvider,
                 expensive: LLMDecisionProvider,
                 threshold: float = 0.75):
        if not 0.5 < threshold <= 1.0:
            raise ValueError("threshold in (0.5, 1.0]")
        self._cheap = cheap
        self._expensive = expensive
        self._threshold = threshold
        #: experiment telemetry: how many escalated
        self.escalations = 0
        self.total_calls = 0

    def choose(self, state: str, question: str,
               options: Sequence[str]) -> Decision:
        self.total_calls += 1
        d = self._cheap.choose(state, question, options)
        if d.confidence >= self._threshold:
            return d
        self.escalations += 1
        return self._expensive.choose(state, question, options)

    def bool(self, state: str, question: str) -> Decision:
        self.total_calls += 1
        d = self._cheap.bool(state, question)
        if d.confidence >= self._threshold:
            return d
        self.escalations += 1
        return self._expensive.bool(state, question)
