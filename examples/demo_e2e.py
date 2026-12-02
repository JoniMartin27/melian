#!/usr/bin/env python3
"""Melian E2E demo: one full contract, end to end.

Runs the real cycle with every component wired up:
contract -> fingerprint approval -> pipeline (Sentinel + Frugal) ->
execution with checkpoints and a human signal -> Watchtower ->
independent validation -> release with receipts.

Usage:
    python examples/demo_e2e.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from melian.adapters.base import ModelRequest
from melian.adapters.middleware.frugal import FrugalMode
from melian.adapters.middleware.sentinel import BudgetLedger, BudgetSentinel
from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.stub import StubProvider
from melian.core.bus import EventBus
from melian.core.executor import ContractExecutor
from melian.core.release import ReleasePipeline
from melian.core.smc import (
    Contract,
    Effect,
    Postcondition,
    StateMachine,
    fingerprint,
)
from melian.observers.watchtower import Watchtower
from melian.validators.framework import (
    Candidate,
    Evidence,
    RiskLevel,
    ValidationFramework,
)


def linea(titulo: str) -> None:
    print(f"\n{'=' * 62}\n  {titulo}\n{'=' * 62}")


def main() -> None:
    # ------------------------------------------------------------------
    linea("1. Contract drafting (the 6 questions)")
    # ------------------------------------------------------------------
    expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat()
    contrato = Contract(
        contract_id="C-0001",
        purpose="Add docstrings to the harness's own adapters module",
        scope_paths=("./melian/adapters",),
        allowed_effects=(Effect.READ, Effect.WRITE),
        allowed_commands=("python -m pytest tests/ -q",),
        forbidden_effects=(Effect.NET, Effect.PUBLISH, Effect.GIT_REMOTE),
        budget_effects=50,
        expires_at=expires,
        postconditions=(
            Postcondition(
                id="tests-verdes",
                description="the full suite passes",
                check_command="python -m pytest tests/ -q",
            ),
        ),
    )
    huella = fingerprint(contrato)
    print(f"  Contract: {contrato.contract_id}")
    print(f"  Purpose: {contrato.purpose}")
    print(f"  May: {[e.value for e in contrato.allowed_effects]}")
    print(f"  Never: {[e.value for e in contrato.forbidden_effects]}")
    print(f"  Budget: {contrato.budget_effects} effects")
    print(f"  Expires: {contrato.expires_at}")
    print(f"  Fingerprint: {huella}")

    # ------------------------------------------------------------------
    linea("2. Human approval (once) and activation")
    # ------------------------------------------------------------------
    smc = StateMachine()
    activo = smc.approve(contrato)
    print(f"  State: DRAFTING -> {smc.state(activo).value.upper()}")
    print("  (the human approves against the fingerprint, not a summary)")

    # ------------------------------------------------------------------
    linea("3. Pipeline: provider + Budget Sentinel + frugal mode")
    # ------------------------------------------------------------------
    ledger = BudgetLedger(budget=20.0)
    stub = StubProvider(scripted_responses=[
        "base.py docstring written",
        "pipeline.py docstring written",
        "registry.py docstring written",
        "stub.py docstring written",
    ])
    pipeline = ProviderPipeline(
        stub,
        BudgetSentinel(ledger),
        FrugalMode(enabled=True),
    )
    bus = EventBus()
    executor = ContractExecutor(pipeline=pipeline, bus=bus, agent_id="hermes-1")

    senales_aplicadas = []
    executor.on_human_signal(
        lambda cid, s: senales_aplicadas.append(s) or print(
            f"  [HOTL] human signal applied at checkpoint: {s}"
        )
    )
    # the human leaves a signal mid-execution (nothing blocks)
    executor.enqueue_signal("C-0001", {"note": "prioritize registry.py"})

    linea("4. Execution with checkpoints (signal applied without stopping the flow)")
    final = executor.run(activo, smc, steps=4, checkpoint_every=1)
    print(f"  Final state: {smc.state(final).value.upper()}")
    print(f"  Model calls: {len(stub.calls)}")
    print(f"  Human signals applied: {len(senales_aplicadas)}")
    print(f"  Recorded spend: {ledger.spent_for(contract='C-0001')}")

    # ------------------------------------------------------------------
    linea("5. Watchtower: bus audit")
    # ------------------------------------------------------------------
    wt = Watchtower(bus)
    hallazgos = wt.scan()
    if hallazgos:
        for f in hallazgos:
            print(f"  FINDING [{f.kind}] {f.contract_id}: {f.detail}")
        wt.enforce(hallazgos)
    else:
        print("  Healthy execution: no drift detected (0 findings)")
    print(f"  Contract events on the bus: {len(bus.history_for('C-0001'))}")
    spans = bus.export_spans()
    print(f"  Exportable as OTel spans: {len(spans)}")

    # ------------------------------------------------------------------
    linea("6. Budget halt and signed extension")
    # ------------------------------------------------------------------
    try:
        pipeline.complete(ModelRequest(
            prompt="one more task",
            metadata={"contract_id": "C-0001", "estimated_cost": 999.0},
        ))
    except Exception as e:
        print(f"  HALT: {type(e).__name__}")
        print(f"         {e}")
    ledger.extend(
        contract_id="C-0001", extra=50.0, approved_by="pdasilva22",
        reason="second batch of docstrings", fingerprint=huella,
    )
    resp = pipeline.complete(ModelRequest(
        prompt="task after extension",
        metadata={"contract_id": "C-0001", "estimated_cost": 5.0},
    ))
    print(f"  After signed extension: '{resp.text}' (resumed)")

    # ------------------------------------------------------------------
    linea("7. Independent validation (never the author)")
    # ------------------------------------------------------------------
    fw = ValidationFramework()
    fw.register_verifier(
        "tests",
        lambda c: Evidence(source="tests", passed=True, detail="137 tests green"),
    )
    fw.register_verifier(
        "4R-readability",
        lambda c: Evidence(source="4R-readability", passed=True, detail="clear docstrings"),
    )
    candidato = Candidate(
        candidate_id="cand-C-0001",
        author_agent="hermes-1",
        lineage=huella,
        revision="r1",
        diff="+ docstrings in 4 modules",
        risk=RiskLevel.HIGH,
    )
    reporte = fw.validate(candidato, verifier_agent="independent-verifier")
    print(f"  Verifier: {reporte.verifier_agent} (author: {candidato.author_agent})")
    print(f"  Evidence: {[(e.source, e.passed) for e in reporte.evidence]}")
    print(f"  Validation: {'PASSES' if reporte.passed else 'FAILS'}")

    # ------------------------------------------------------------------
    linea("8. Release: Alpha -> Validation (with receipts)")
    # ------------------------------------------------------------------
    release = ReleasePipeline()
    release.submit_evidence("tests", True, "137 passing")
    release.submit_evidence("coverage", True, "97%")
    release.submit_evidence("ci-green", True, "main sustained")
    release.promote(approved_by="pdasilva22")
    print(f"  Release stage: {release.stage().value.upper()}")
    print(f"  Allowed usage: {release.allowed_usage()}")
    print(f"  Receipts integrity: {release.receipts_integrity()}")

    linea("SUMMARY")
    print(f"  Contract {final.contract_id}: {smc.state(final).value}")
    print(f"  HOTL: {len(senales_aplicadas)} signal(s) applied without blocking")
    print(f"  Cost: {ledger.spent_for(contract='C-0001')} of {20 + 50} extended")
    print(f"  Drift: {len(hallazgos)} findings")
    print(f"  Independent validation: {'PASSES' if reporte.passed else 'FAILS'}")
    print(f"  Release: {release.stage().value} (receipts intact)")
    print("\n  The harness's full cycle works end to end.")


if __name__ == "__main__":
    main()
