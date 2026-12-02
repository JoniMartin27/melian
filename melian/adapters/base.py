"""Data models and interface for the model provider.

The harness core ONLY knows this module: no component of
melian/core may import a concrete adapter (AGENTS.md rule).

Distilled ideas:
- litellm: unified interface, pre/post hooks (here via pipeline).
- support statuses declared with evidence, not on faith.
- besides by provider, adapters can differentiate
  themselves by API dialect (the registry allows this).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterator, Optional


class FinishReason(str, Enum):
    STOP = "stop"
    LENGTH = "length"
    ERROR = "error"


@dataclass(frozen=True)
class Usage:
    """Measurable consumption of a call. Base of the Budget Sentinel.

    Vocabulary aligned with the OTel LLM conventions (OpenLLMetry
    OL-2) so that the event bus and the Watchtower speak the same
    language from day 1.
    """
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0  # currency normalized by the adapter


@dataclass(frozen=True)
class ModelRequest:
    """Immutable request to the model.

    `metadata` carries the governance correlation (contract_id,
    spec_id, agent_id) that the event bus and the Sentinel will consume.
    """
    prompt: str
    system: Optional[str] = None
    history: tuple = field(default_factory=tuple)  # ((role, content), ...)
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ModelResponse:
    text: str
    finish_reason: FinishReason = FinishReason.STOP
    usage: Usage = field(default_factory=Usage)
    raw: object = None  # original provider response, for debugging


@dataclass(frozen=True)
class Capabilities:
    """What this provider supports."""
    streaming: bool = False
    tool_calling: bool = False
    context_window: int = 0


@dataclass(frozen=True)
class SupportStatus:
    """Adapter support status with evidence .

    - SUPPORTED: passes the parity canary; fit for production.
    - DEGRADED_SAFE: works with a declared ceiling (limitations mandatory).
    - UNVERIFIED: still without evidence; unfit for critical decisions.

    `evidence` cites the canary or experiment backing the status.
    """
    status: str  # SUPPORTED | DEGRADED_SAFE | UNVERIFIED
    evidence: str
    limitations: tuple = ()


class IModelProvider(ABC):
    """Contract that every adapter must fulfill.

    A new provider is added by implementing this class and
    registering it with @register: never by touching melian/core.
    """

    name: str = "abstract"

    @abstractmethod
    def complete(self, request: ModelRequest) -> ModelResponse:
        """Standard blocking call."""

    @abstractmethod
    def capabilities(self) -> Capabilities:
        """What this provider supports."""

    def stream(self, request: ModelRequest) -> Iterator[str]:
        """Optional streaming; by default falls back to complete in one chunk."""
        yield self.complete(request).text

    def count_tokens(self, text: str) -> int:
        """Default estimate; each adapter can refine it."""
        return max(1, len(text) // 4)

    @abstractmethod
    def support_status(self) -> SupportStatus:
        """Support status backed by evidence."""
