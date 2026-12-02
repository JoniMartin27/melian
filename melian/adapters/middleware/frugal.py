"""Frugal mode.

Activatable middleware (global or per contract) that reduces cost per
task: it compresses repetitive inputs, adds a concise-style directive,
and keeps measurable savings statistics.

Distilled ideas:
- caveman: compression of tool outputs/logs BEFORE reading them (80%+
  of the savings); concise style with the code intact; measure the
  savings honestly.
- claw-compactor: compression without inference cost (deterministic,
  repeated lines); reversible in the sense that the unique line
  survives and what was folded is noted.
- minimal startup; only compress when it pays off.
- Savings are measured (stats per contract) — never presumed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..base import ModelRequest, ModelResponse

#: threshold above which to compress (short prompts are left untouched)
_MIN_COMPRESS_CHARS = 400


@dataclass
class _Stats:
    requests: int = 0
    chars_before: int = 0
    chars_after: int = 0
    by_contract: dict = field(default_factory=dict)


class FrugalMode:
    """Activatable middleware for compression and concise style."""

    name = "frugal"

    def __init__(self, enabled: bool = True, contracts: tuple = ()):
        """
        Empty `contracts` with enabled=True applies to everyone; with
        values, only to those contract_ids (activatable per contract, BR-4.1).
        """
        self._enabled = enabled
        self._contracts = set(contracts)
        self._stats = _Stats()

    def _applies(self, request: ModelRequest) -> bool:
        if self._contracts:
            # explicit whitelist: active ONLY for those contracts
            return request.metadata.get("contract_id") in self._contracts
        return self._enabled

    # -- deterministic compression of repeated lines ---------------------
    @staticmethod
    def _fold_repeated_lines(text: str) -> str:
        """Folds runs of identical lines: `line x50` -> `line x2 (x48 more)`.

        Deterministic and without inference cost (claw-compactor).
        Unique lines survive intact: no information is lost.
        """
        lines = text.split("\n")
        out: list[str] = []
        i = 0
        while i < len(lines):
            j = i
            while j < len(lines) and lines[j] == lines[i]:
                j += 1
            run = j - i
            if run >= 3:
                out.append(f"{lines[i]} x{run}")
            else:
                out.extend([lines[i]] * run)
            i = j
        return "\n".join(out)

    # -- middleware -------------------------------------------------------
    def pre(self, request: ModelRequest) -> ModelRequest:
        if not self._applies(request):
            return request

        prompt = request.prompt
        compressed = (
            self._fold_repeated_lines(prompt)
            if len(prompt) >= _MIN_COMPRESS_CHARS
            else prompt
        )
        system = request.system or ""
        directive = (
            "Concise style: reply with exact and complete code, "
            "minimal prose, no preamble or repetition."
        )
        new_system = f"{system}\n{directive}".strip() if system else directive

        # savings accounting
        self._stats.requests += 1
        self._stats.chars_before += len(prompt)
        self._stats.chars_after += len(compressed)
        cid = request.metadata.get("contract_id", "unattributed")
        entry = self._stats.by_contract.setdefault(
            cid, {"requests": 0, "saved": 0}
        )
        entry["requests"] += 1
        entry["saved"] += len(prompt) - len(compressed)

        return ModelRequest(
            prompt=compressed,
            system=new_system,
            history=request.history,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            metadata=dict(request.metadata, frugal=True),
        )

    def post(self, response: ModelResponse) -> ModelResponse:
        return response

    # -- statistics -------------------------------------------------------
    def stats(self) -> dict:
        total_before = self._stats.chars_before or 1
        ratio = self._stats.chars_after / total_before
        return {
            "requests": self._stats.requests,
            "chars_before": self._stats.chars_before,
            "chars_after": self._stats.chars_after,
            "compression_ratio": round(ratio, 4),
            "by_contract": dict(self._stats.by_contract),
        }
