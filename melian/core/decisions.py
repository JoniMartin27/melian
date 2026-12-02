"""IDecisionProvider: typed decisions with probabilities.

.. note::
   Component of **Melian**. Third family of
   adapters, alongside IModelProvider (brains) and
   IAgentProvider (hands): **judgments**.

Why a separate interface
--------------------------
A decision model (Jev/Kev typology) does not generate text:
it receives a state and CLOSED questions and returns an option plus
the probability of each option — in one pass, at a cost of cents.
The harness decides constantly (split or not, is it drift, retry)
and paying for every micro-decision with an expensive generative
LLM is measurable waste (see experiments/RESULT.md).

The two typed judgments
-----------------------
- ``choose(state, question, options)``: picks ONE of the options
  and returns the probability of EACH one (Jev's Choice).
- ``bool(state, question)``: probability that the statement
  is true (Jev's Noul) — returned as a Decision over
  (YES, NO).

Implementations: :class:`LLMDecisionProvider` (any
IModelProvider as judge — the one that can be tested TODAY) and
:class:`CascadeDecisionProvider` (cheap judge first; if its
confidence does not reach the threshold, the expensive one takes
over). When there is a key for a real decision model, its adapter
implements this same interface and the cascade improves on its
own.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional, Sequence


@dataclass(frozen=True)
class Decision:
    """A judge's typed answer, with its probabilities."""

    answer: str                    # the chosen option
    probabilities: dict = field(default_factory=dict)
    #: provenance: which judge decided ('cheap', 'expensive')
    decided_by: str = ""

    @property
    def confidence(self) -> float:
        """The probability assigned to the chosen answer."""
        return float(self.probabilities.get(self.answer, 0.0))


class IDecisionProvider(ABC):
    """Interface of the harness's judges."""

    name: str = "decision"

    @abstractmethod
    def choose(self, state: str, question: str,
               options: Sequence[str]) -> Decision:
        """Chooses one of `options` for `question` given `state`."""

    @abstractmethod
    def bool(self, state: str, question: str) -> Decision:
        """Probability that `question` is true given `state`
        — a Decision over ("SI", "NO")."""
