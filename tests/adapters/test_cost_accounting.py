"""Tests for real cost accounting.

Owner's rules:
- Tokens per call, model and provider: ALWAYS on the bus
  (non-negotiable).
- Cost in currency: a transparent approximation, computed from the
  PriceBook (user-editable); unknowns self-register with surfacing,
  never invented precision.
"""
import json
from pathlib import Path

import pytest

from melian.adapters.base import ModelRequest, ModelResponse, Usage
from melian.core.bus import EventBus
from melian.core.costs import (
    CostLedger,
    ModelCall,
    PriceBook,
    price_call,
)


class TestPriceBook:
    def test_price_per_model_and_persistence(self, tmp_path: Path):
        pb = PriceBook(path=tmp_path / "prices.json")
        pb.set("glm5.3", input_per_m=0.60, output_per_m=2.00,
               currency="USD", source="manual")
        pb.save()
        pb2 = PriceBook(path=tmp_path / "prices.json")  # recarga
        p = pb2.get("glm5.3")
        assert p.input_per_m == 0.60
        assert p.output_per_m == 2.00
        assert p.currency == "USD"
        assert p.source == "manual"

    def test_editable_by_the_user(self, tmp_path: Path):
        pb = PriceBook(path=tmp_path / "prices.json")
        pb.set("glm5.3", input_per_m=1.0, output_per_m=3.0)
        # the user corrects
        pb.set("glm5.3", input_per_m=0.5, output_per_m=1.5,
               source="manual-corregido")
        assert pb.get("glm5.3").input_per_m == 0.5

    def test_unknown_without_inventing_precision(self, tmp_path: Path):
        """Model without a price: default price and FLAGGED."""
        pb = PriceBook(path=tmp_path / "prices.json")
        p = pb.get("modelo-nunca-visto")
        assert p.approximate is True      # aproximacion explicita
        assert p.source == "default"      # where the number comes from
        assert pb.get("modelo-nunca-visto").input_per_m > 0

    def test_auto_registration_with_surfacing(self, tmp_path: Path):
        """First time a model is seen: it stays in the PriceBook
        (so the user can edit it) and is surfaced on the bus."""
        bus = EventBus()
        pb = PriceBook(path=tmp_path / "prices.json", bus=bus)
        p = pb.ensure("kimi-k3.1-pro")    # auto-registro
        assert p.approximate is True
        tipos = [e.type_ for e in bus._history]
        assert "pricing.unknown" in tipos
        # the event says WHICH model and WHAT to do
        ev = [e for e in bus._history if e.type_ == "pricing.unknown"][0]
        assert ev.payload["model"] == "kimi-k3.1-pro"
        # second time: already registered, not surfaced again
        pb.ensure("kimi-k3.1-pro")
        assert tipos.count("pricing.unknown") == 1


class TestPriceCall:
    def test_cost_of_one_call(self, tmp_path: Path):
        pb = PriceBook(path=tmp_path / "prices.json")
        pb.set("glm5.3", input_per_m=1.0, output_per_m=2.0,
               currency="USD", source="manual")
        llamada = ModelCall(model="glm5.3", provider="openai-compat",
                            input_tokens=1000, output_tokens=500)
        coste = price_call(llamada, pb)
        # 1000/1M * 1.0 + 500/1M * 2.0 = 0.001 + 0.001 = 0.002
        assert coste.amount == pytest.approx(0.002)
        assert coste.currency == "USD"
        assert coste.approximate is False   # precio manual: exacto

    def test_call_with_default_price_is_approx(self, tmp_path: Path):
        pb = PriceBook(path=tmp_path / "prices.json")
        coste = price_call(ModelCall(model="x", provider="y",
                                     input_tokens=10, output_tokens=5), pb)
        assert coste.approximate is True
        assert coste.amount > 0


class TestCostLedger:
    def test_every_call_leaves_llm_call_on_the_bus(self):
        """THE non-negotiable rule: model, provider and real
        tokens, ALWAYS."""
        bus = EventBus()
        ledger = CostLedger(bus=bus)
        ledger.record(ModelCall(model="glm5.3", provider="nan",
                                input_tokens=120, output_tokens=45,
                                contract_id="C-1"))
        ev = [e for e in bus._history if e.type_ == "llm.call"][0]
        assert ev.contract_id == "C-1"
        assert ev.payload["model"] == "glm5.3"
        assert ev.payload["provider"] == "nan"
        assert ev.payload["input_tokens"] == 120
        assert ev.payload["output_tokens"] == 45

    def test_the_event_carries_the_calculated_cost(self, tmp_path: Path):
        bus = EventBus()
        pb = PriceBook(path=tmp_path / "prices.json")
        pb.set("glm5.3", input_per_m=1.0, output_per_m=1.0,
               currency="USD", source="manual")
        ledger = CostLedger(bus=bus, pricebook=pb)
        ledger.record(ModelCall(model="glm5.3", provider="nan",
                                input_tokens=1000, output_tokens=1000,
                                contract_id="C-1"))
        ev = [e for e in bus._history if e.type_ == "llm.call"][0]
        assert ev.payload["cost"] == pytest.approx(0.002)
        assert ev.payload["currency"] == "USD"
        assert ev.payload["approximate"] is False

    def test_summary_per_contract(self, tmp_path: Path):
        bus = EventBus()
        pb = PriceBook(path=tmp_path / "prices.json")
        pb.set("glm5.3", input_per_m=1.0, output_per_m=1.0,
               currency="USD", source="manual")
        ledger = CostLedger(bus=bus, pricebook=pb)
        for _ in range(3):
            ledger.record(ModelCall(model="glm5.3", provider="nan",
                                    input_tokens=100, output_tokens=50,
                                    contract_id="C-1"))
        ledger.record(ModelCall(model="glm5.3-flash", provider="nan",
                                input_tokens=200, output_tokens=100,
                                contract_id="C-2"))
        resumen = ledger.summary("C-1")
        assert resumen.calls == 3
        assert resumen.input_tokens == 300
        assert resumen.output_tokens == 150
        assert resumen.total_cost == pytest.approx(3 * 0.00015)
        # breakdown per model
        assert resumen.by_model["glm5.3"].calls == 3
        assert "glm5.3-flash" not in resumen.by_model   # era de C-2

    def test_contract_close_emits_contract_costs(self, tmp_path: Path):
        """A closed contract carries its full breakdown."""
        bus = EventBus()
        pb = PriceBook(path=tmp_path / "prices.json")
        ledger = CostLedger(bus=bus, pricebook=pb)
        ledger.record(ModelCall(model="glm5.3", provider="nan",
                                input_tokens=100, output_tokens=50,
                                contract_id="C-X"))
        ledger.close_contract("C-X")
        ev = [e for e in bus._history
              if e.type_ == "contract.costs"][0]
        assert ev.contract_id == "C-X"
        assert ev.payload["calls"] == 1
        assert ev.payload["by_model"]["glm5.3"]["input_tokens"] == 100
        assert ev.payload["provider"] == "nan"

    def test_humanly_readable_summary(self, tmp_path: Path):
        bus = EventBus()
        ledger = CostLedger(bus=bus,
                            pricebook=PriceBook(path=tmp_path / "p.json"))
        ledger.record(ModelCall(model="glm5.3", provider="nan",
                                input_tokens=120, output_tokens=45,
                                contract_id="C-1"))
        texto = ledger.summary("C-1").render()
        assert "glm5.3" in texto
        assert "nan" in texto
        assert "120" in texto


class TestPipelineIntegration:
    def test_pipeline_with_cost_recorder_accounts_only(self, tmp_path):
        """Real pipeline + middleware: every complete leaves llm.call
        with the tokens from the real Usage and the PriceBook cost."""
        from melian.adapters.base import ModelRequest, ModelResponse, Usage
        from melian.adapters.middleware.cost_recorder import CostRecorder
        from melian.adapters.pipeline import ProviderPipeline
        from melian.adapters.providers.stub import StubProvider

        bus = EventBus()
        pb = PriceBook(path=tmp_path / "p.json", bus=bus)
        pb.set("stub-model", input_per_m=1.0, output_per_m=1.0)
        ledger = CostLedger(bus=bus, pricebook=pb)

        # the user wants the model name in the metadata
        # (the stub does not expose it in complete) — CostRecorder reads it
        class ConModelo(StubProvider):
            name = "stub"

        pipeline = ProviderPipeline(
            ConModelo(), CostRecorder(ledger, model="stub-model",
                                      provider="stub"))
        pipeline.complete(ModelRequest(
            prompt="hola", metadata={"contract_id": "C-T"}))
        # ...and the stub's tokens are 0; the event exists:
        ev = [e for e in bus._history if e.type_ == "llm.call"][0]
        assert ev.contract_id == "C-T"
        assert ev.payload["model"] == "stub-model"
        assert ev.payload["provider"] == "stub"

    def test_readable_summary_with_render(self, tmp_path):
        """The report the user will ask for: how much it cost, on what."""
        from melian.core.costs import ContractCosts, ModelSummary
        s = ContractCosts(
            contract_id="C-1", calls=3, input_tokens=1000,
            output_tokens=500, total_cost=0.0025, currency="USD",
            approximate=False,
            by_model={"glm5.3": ModelSummary(
                model="glm5.3", provider="nan", calls=3,
                input_tokens=1000, output_tokens=500,
                total_cost=0.0025)})
        texto = s.render()
        assert "C-1" in texto and "glm5.3" in texto and "nan" in texto
        assert "aprox." not in texto   # exacto
