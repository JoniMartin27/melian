"""Tests for frugal mode.

Per-contract activatable middleware that reduces cost per task:
input compression, concise style and code-mode preference.

Ideas: caveman (tool output compression, -42.9% cost/session);
Hermes HA-6 (code-mode via RPC); Switchyard (cost-based routing);
minimal startup, the rest on demand; claw-compactor
(reversible compression, zero inference cost).
"""
import pytest

from melian.adapters.base import ModelRequest
from melian.adapters.middleware.frugal import FrugalMode
from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.stub import StubProvider


class TestActivation:
    def test_disabled_does_not_touch_the_request(self):
        frugal = FrugalMode(enabled=False)
        req = ModelRequest(prompt="hola", metadata={"contract_id": "C-1"})
        assert frugal.pre(req) is req or frugal.pre(req).prompt == "hola"

    def test_activatable_per_contract(self):
        frugal = FrugalMode(enabled=False, contracts=("C-1",))
        req_c1 = ModelRequest(prompt="hola", metadata={"contract_id": "C-1"})
        req_c2 = ModelRequest(prompt="hola", metadata={"contract_id": "C-2"})
        assert len(frugal.pre(req_c1).prompt) != len("hola") or frugal.pre(req_c1).system
        # C-2 is not in the list: untouched
        out2 = frugal.pre(req_c2)
        assert out2.prompt == "hola" and not out2.system


class TestInputCompression:
    def test_folds_repeated_log_lines(self):
        """Caveman's biggest source of savings: repetitive logs/outputs."""
        frugal = FrugalMode(enabled=True)
        log = "\n".join(["same line"] * 50 + ["unique error here"] + ["same line"] * 50)
        req = ModelRequest(prompt=log)
        out = frugal.pre(req)
        assert len(out.prompt) < len(log)
        # the single line survives: no critical information is lost
        assert "unique error here" in out.prompt

    def test_the_short_prompt_stays_intact(self):
        frugal = FrugalMode(enabled=True)
        req = ModelRequest(prompt="arregla el bug del parser")
        out = frugal.pre(req)
        assert out.prompt == "arregla el bug del parser"

    def test_adds_concise_style_directive(self):
        """Caveman: concise responses with code intact."""
        frugal = FrugalMode(enabled=True)
        out = frugal.pre(ModelRequest(prompt="hola"))
        assert out.system and "concise" in out.system.lower()


class TestStatistics:
    def test_measures_accumulated_savings(self):
        """savings are measured, not presumed."""
        frugal = FrugalMode(enabled=True)
        log = "x" * 5000
        frugal.pre(ModelRequest(prompt=log))
        frugal.pre(ModelRequest(prompt="corto"))
        stats = frugal.stats()
        assert stats["requests"] == 2
        assert stats["chars_before"] >= stats["chars_after"]
        assert 0.0 <= stats["compression_ratio"] <= 1.0

    def test_stats_include_savings_per_contract(self):
        frugal = FrugalMode(enabled=True)
        frugal.pre(ModelRequest(prompt="y" * 3000, metadata={"contract_id": "C-1"}))
        frugal.pre(ModelRequest(prompt="z" * 2000, metadata={"contract_id": "C-2"}))
        stats = frugal.stats()
        assert "C-1" in stats["by_contract"] and "C-2" in stats["by_contract"]


class TestInPipeline:
    def test_coexists_with_the_sentinel(self):
        """Frugal mode and Sentinel in the same pipeline: compatible."""
        from melian.adapters.middleware.sentinel import BudgetLedger, BudgetSentinel

        ledger = BudgetLedger(budget=1000.0)
        pipe = ProviderPipeline(
            StubProvider(scripted_responses=["ok"]),
            BudgetSentinel(ledger),
            FrugalMode(enabled=True),
        )
        resp = pipe.complete(
            ModelRequest(prompt="y" * 4000, metadata={"contract_id": "C-1", "estimated_cost": 1.0})
        )
        assert resp.text == "ok"
        assert ledger.spent_for(contract="C-1") == 1.0
