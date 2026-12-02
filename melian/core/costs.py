"""Real cost accounting.

.. note::
   Component of **Melian**. Answers the question:
   "how much did this contract cost — in tokens, in currency,
   with which model and provider?"

Rules (from the owner)
----------------------
1. **Non-negotiable**: every call leaves an ``llm.call`` event on
   the bus with the REAL model, provider and tokens. This never
   depends on tables or the network — it is the system's ground
   truth.
2. **Cost in currency = transparent approximation**: computed from
   the :class:`PriceBook` (persisted, user-editable). A model with
   no price self-registers with the default price, FLAGGED
   ``approximate``, and surfaces ``pricing.unknown`` — precision
   is never invented.
3. On contract close: ``contract.costs`` with the full breakdown.

Price auto-discovery is best-effort by design: the reliability of
"finding the price of an LLM on the internet" is not controllable,
so the default approximation is what is guaranteed and manual
editing is the path to precision.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .bus import EventBus


# ---------------------------------------------------------------------------
# PriceBook: per-model prices, persistent and editable
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelPrice:
    """Price of a model (USD per million tokens)."""

    input_per_m: float
    output_per_m: float
    currency: str = "USD"
    #: manual (exact) | default (approximation) | fetched (external origin)
    source: str = "default"

    @property
    def approximate(self) -> bool:
        return self.source != "manual"


#: default price: a conservative approximation, FLAGGED
DEFAULT_INPUT_PER_M = 1.0
DEFAULT_OUTPUT_PER_M = 2.0


class PriceBook:
    """Per-model price table — persisted and editable.

    The user can correct any price (``set`` with
    ``source="manual"`` makes it exact). Models seen for the first
    time self-register with the default price and are surfaced on
    the bus: the user knows it is an approximation and where to
    correct it.
    """

    def __init__(self, path, bus: Optional[EventBus] = None):
        self._path = Path(path)
        self._bus = bus
        self._prices: dict[str, ModelPrice] = {}
        self._load()

    # -- persistence -------------------------------------------------------
    def _load(self) -> None:
        if self._path.exists():
            try:
                datos = json.loads(self._path.read_text(encoding="utf-8"))
                for modelo, p in datos.items():
                    self._prices[modelo] = ModelPrice(
                        input_per_m=float(p["input_per_m"]),
                        output_per_m=float(p["output_per_m"]),
                        currency=p.get("currency", "USD"),
                        source=p.get("source", "default"))
            except (json.JSONDecodeError, KeyError, ValueError):
                pass   # corrupt table: start from scratch (editable)

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        datos = {m: {"input_per_m": p.input_per_m,
                     "output_per_m": p.output_per_m,
                     "currency": p.currency,
                     "source": p.source}
                 for m, p in self._prices.items()}
        self._path.write_text(
            json.dumps(datos, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")

    # -- API ---------------------------------------------------------------
    def set(self, model: str, input_per_m: float, output_per_m: float,
            currency: str = "USD", source: str = "manual") -> ModelPrice:
        """Set or correct a model's price (persist with save)."""
        precio = ModelPrice(input_per_m=float(input_per_m),
                            output_per_m=float(output_per_m),
                            currency=currency, source=source)
        self._prices[model] = precio
        self.save()
        return precio

    def get(self, model: str) -> ModelPrice:
        """Price of a model; unknown = approximate default."""
        if model not in self._prices:
            self._prices[model] = ModelPrice(
                input_per_m=DEFAULT_INPUT_PER_M,
                output_per_m=DEFAULT_OUTPUT_PER_M,
                source="default")
        return self._prices[model]

    def ensure(self, model: str) -> ModelPrice:
        """Auto-registration with surfacing: the first time a
        model is seen, it lands in the book and the bus says so
        (only once)."""
        precio = self.get(model)
        if precio.source == "default" and self._bus is not None:
            ya_surfeado = any(
                e.type_ == "pricing.unknown"
                and e.payload.get("model") == model
                for e in self._bus._history)
            if not ya_surfeado:
                self._bus.emit("pricing.unknown", contract_id="-",
                               agent_id="pricebook",
                               payload={
                                   "model": model,
                                   "input_per_m": precio.input_per_m,
                                   "output_per_m": precio.output_per_m,
                                   "detail": ("default price "
                                              "(approximation): edit it in "
                                              f"{self._path}")})
                self.save()
        return precio

    def known(self) -> list[str]:
        return sorted(self._prices)


# ---------------------------------------------------------------------------
# The call and its cost
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelCall:
    """A call to a model — the unit of truth."""

    model: str
    provider: str
    input_tokens: int
    output_tokens: int
    contract_id: str = "-"


@dataclass(frozen=True)
class CallCost:
    """The cost in currency of a call (approx. if the price is)."""

    amount: float
    currency: str
    approximate: bool


def price_call(llamada: ModelCall, pricebook: PriceBook) -> CallCost:
    """Computes the call's cost using the PriceBook."""
    precio = pricebook.get(llamada.model)
    amount = (llamada.input_tokens / 1_000_000 * precio.input_per_m
              + llamada.output_tokens / 1_000_000 * precio.output_per_m)
    return CallCost(amount=round(amount, 8), currency=precio.currency,
                    approximate=precio.approximate)


# ---------------------------------------------------------------------------
# CostLedger: per-contract accounting with summary and close
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelSummary:
    """Per-model breakdown within a contract."""

    model: str
    provider: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost: float = 0.0
    approximate: bool = False


@dataclass(frozen=True)
class ContractCosts:
    """The complete cost of a contract."""

    contract_id: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost: float = 0.0
    currency: str = "USD"
    approximate: bool = False
    by_model: dict = field(default_factory=dict)

    def render(self) -> str:
        """Human-readable summary."""
        lineas = [f"Cost of {self.contract_id}: "
                  f"{self.calls} calls, "
                  f"{self.input_tokens} tokens in / "
                  f"{self.output_tokens} out, "
                  f"{self.total_cost:.6f} {self.currency}"
                  + (" (approx.)" if self.approximate else "")]
        for m, s in sorted(self.by_model.items()):
            lineas.append(
                f"  - {s.model} [{s.provider}] "
                f"{s.calls} calls, {s.input_tokens}/{s.output_tokens} "
                f"tokens, {s.total_cost:.6f}"
                + (" approx." if s.approximate else ""))
        return "\n".join(lineas)


class CostLedger:
    """Charges calls to contracts; ALWAYS audits on the bus.

    Parameters
    ----------
    bus
       Every call emits ``llm.call`` (the non-negotiable rule).
    pricebook
       For the cost in currency. None = no cost (tokens only).
    """

    def __init__(self, bus: EventBus,
                 pricebook: Optional[PriceBook] = None):
        self._bus = bus
        self._pb = pricebook
        self._calls: dict[str, list] = {}   # contract_id -> [ModelCall]

    def record(self, llamada: ModelCall) -> None:
        """Records the call: ALWAYS to the bus with real
        model/provider/tokens; the cost goes IF a PriceBook exists."""
        self._calls.setdefault(llamada.contract_id, []).append(llamada)
        payload = {"model": llamada.model,
                   "provider": llamada.provider,
                   "input_tokens": llamada.input_tokens,
                   "output_tokens": llamada.output_tokens}
        if self._pb is not None:
            self._pb.ensure(llamada.model)
            coste = price_call(llamada, self._pb)
            payload["cost"] = coste.amount
            payload["currency"] = coste.currency
            payload["approximate"] = coste.approximate
        self._bus.emit("llm.call", contract_id=llamada.contract_id,
                       agent_id=llamada.provider, payload=payload)

    def summary(self, contract_id: str) -> ContractCosts:
        """Full contract breakdown (per model included)."""
        llamadas = self._calls.get(contract_id, [])
        por_modelo: dict = {}
        total = ContractCosts(contract_id=contract_id)
        desglose: dict = {}
        for l in llamadas:
            clave = (l.model, l.provider)
            s = desglose.setdefault(
                clave, {"calls": 0, "in": 0, "out": 0, "cost": 0.0,
                        "approx": False})
            s["calls"] += 1
            s["in"] += l.input_tokens
            s["out"] += l.output_tokens
            if self._pb is not None:
                c = price_call(l, self._pb)
                s["cost"] += c.amount
                s["approx"] = s["approx"] or c.approximate
        by_model = {}
        for (modelo, provider), s in sorted(desglose.items()):
            by_model[modelo] = ModelSummary(
                model=modelo, provider=provider, calls=s["calls"],
                input_tokens=s["in"], output_tokens=s["out"],
                total_cost=round(s["cost"], 8),
                approximate=s["approx"])
        return ContractCosts(
            contract_id=contract_id,
            calls=len(llamadas),
            input_tokens=sum(l.input_tokens for l in llamadas),
            output_tokens=sum(l.output_tokens for l in llamadas),
            total_cost=round(sum(s.total_cost
                                 for s in by_model.values()), 8),
            approximate=any(s.approximate
                            for s in by_model.values()),
            by_model=by_model)

    def close_contract(self, contract_id: str) -> None:
        """Close: ``contract.costs`` on the bus with the breakdown."""
        s = self.summary(contract_id)
        self._bus.emit(
            "contract.costs", contract_id=contract_id,
            agent_id="cost-ledger",
            payload={"calls": s.calls,
                     "input_tokens": s.input_tokens,
                     "output_tokens": s.output_tokens,
                     "total_cost": s.total_cost,
                     "currency": s.currency,
                     "approximate": s.approximate,
                     "by_model": {m: {"provider": x.provider,
                                      "calls": x.calls,
                                      "input_tokens": x.input_tokens,
                                      "output_tokens": x.output_tokens,
                                      "total_cost": x.total_cost}
                                  for m, x in s.by_model.items()},
                     "provider": (next(iter(s.by_model.values())).provider
                                  if s.by_model else "-")})
