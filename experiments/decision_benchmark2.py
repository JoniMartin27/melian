"""Benchmark-2: SUBTLE cases where the judge can err.

The reviewer is right: benchmark-1 had a ceiling effect (100% flash =
the cascade could not win). The decisive question left unmeasured:
when the cheap judge GETS IT WRONG, does its self-reported confidence
drop? If it errs with high confidence, the self-reported cascade is
dead for real (not trivially). If it errs with low confidence, the
cascade has real value.

Cases built by STRUCTURE (truth by construction, not by opinion):
each case either (a) enumerates >=2 genuinely independent actions ->
DIVIDE, or (b) describes exactly ONE action (with internal steps) ->
ATOMIC. Near-miss pairs: the surface form misleads (many words for
atomics; few for composites; multiple verbs that are a single
action).
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from melian.adapters.decisions.providers import (CascadeDecisionProvider,
                                              LLMDecisionProvider)
from experiments.decision_benchmark import TokenCounter, buscar_clave

# --- ATOMICS that LOOK composite (trap: long/verbose surface) ---
ATOMIC_TRAPS = [
    # one action with internal steps, not independent actions
    "write a test for the signals module covering drain, confirm and the error cases, with fixtures and full teardown",
    "fix the typo on line 42 and, if the linter complains about other nearby lines in the same block, fix those too so the file is left clean",
    "update the package version in pyproject.toml, the README badge and the CHANGELOG — everything that mentions the current version",
    "add docstrings to all public methods of orchestrator.py following the style of the existing ones",
    "debug the failing test: read the traceback, isolate the guilty line and apply the minimal fix",
    "migrate the config.yaml file to config.toml (a single file, direct conversion)",
    "rewrite the bus.py module docstring so it reflects rotation and restore_all",
    "clean up the unused imports across the whole src/ tree (a single linter pass with autofix)",
    "lower the coverage threshold from 97 to 95 in the CI configuration and update the README badge",
    "write the ADR for the killpg runner decision (one document, one decision)",
]

# --- COMPOSITES that LOOK atomic (trap: few words / one verb) ---
COMPOSITE_TRAPS = [
    # one verb, but the object implies independent parts
    "internationalize the application",
    "make the API auditable",
    "add multi-tenant support",
    "instrument the service with observability",
    "fix the login",
    "put the payments module into production",
    "port the project from Python to Rust",
    "make the user base GDPR-compliant",
    "set up the complete staging environment",
    "document the API for external consumers",
]

# --- buried counting cases (a documented weakness of decision models) ---
COUNTING = [
    ("the ticket asks for three independent things: (1) fix the save button, (2) add the email field to the form, (3) write the form's tests", "DIVIDE"),
    ("a single thing: fix the save button (fixing it will require verifying that the form is still valid)", "ATOMIC"),
    ("all 14 REST endpoints must be migrated to GraphQL", "DIVIDE"),
    ("the /users endpoint must be migrated to GraphQL (just that one)", "ATOMIC"),
    ("the client reports that the import must support CSV and also JSON, and additionally a preview view before importing", "DIVIDE"),
    ("add CSV support to the existing import", "ATOMIC"),
    ("the release needs: a version bump, changelog, tag and package publication with final verification in a clean environment", "DIVIDE"),
    ("bump the package version", "ATOMIC"),
    ("the task encompasses database setup, initial data seeding and writing the migration that drops the old table", "DIVIDE"),
    ("write the migration that drops the old table", "ATOMIC"),
]

CASES = ([(t, "ATOMIC") for t in ATOMIC_TRAPS]
         + [(t, "DIVIDE") for t in COMPOSITE_TRAPS]
         + COUNTING)

QUESTION = ("Is it worth splitting this software task into independent "
            "subbranches, or is it atomic and should run in one go?")


def evaluar(juez, casos):
    detalles = []
    for tarea, etiqueta in casos:
        d = juez.choose(state=f"Task: {tarea}", question=QUESTION,
                        options=["DIVIDE", "ATOMIC"])
        detalles.append({"esperado": etiqueta, "obtenido": d.answer,
                         "ok": d.answer == etiqueta,
                         "confianza": round(d.confidence, 3),
                         "decidido_por": d.decided_by,
                         "tarea": tarea[:60]})
    return detalles


def main():
    key = buscar_clave()
    base = "https://api.your-endpoint.example/v1"
    if not key:
        print("NO API KEY")
        return 1

    # B2: flash alone — measuring errors and their confidence
    cont_b = TokenCounter()
    juez_b = LLMDecisionProvider(
        pipeline=cont_b.wrap(base, key, "glm5.3-flash"),
        judge_name="cheap")
    print(f"B2: flash on {len(CASES)} subtle cases...", flush=True)
    det_b = evaluar(juez_b, CASES)
    errores = [d for d in det_b if not d["ok"]]
    aciertos = [d for d in det_b if d["ok"]]
    print(f"flash: {len(aciertos)}/{len(CASES)} "
          f"({100*len(aciertos)/len(CASES):.0f}%), "
          f"{len(errores)} errors")
    if errores:
        print(f"  confidence on ERRORS:  mean "
              f"{statistics.mean(d['confianza'] for d in errores):.3f} "
              f"(n={len(errores)})")
    if aciertos:
        print(f"  confidence on HITS:    mean "
              f"{statistics.mean(d['confianza'] for d in aciertos):.3f} "
              f"(n={len(aciertos)})")

    # C2: cascade on the same cases — does it fix the errors?
    cont_c_cheap = TokenCounter()
    cont_c_exp = TokenCounter()
    juez_c = CascadeDecisionProvider(
        cheap=LLMDecisionProvider(
            pipeline=cont_c_cheap.wrap(base, key, "glm5.3-flash"),
            judge_name="cheap"),
        expensive=LLMDecisionProvider(
            pipeline=cont_c_exp.wrap(base, key, "glm5.3"),
            judge_name="expensive"),
        threshold=0.75)
    print("C2: cascade (threshold 0.75) on the same cases...", flush=True)
    det_c = evaluar(juez_c, CASES)
    ok_c = sum(1 for d in det_c if d["ok"])
    print(f"cascade: {ok_c}/{len(CASES)} ({100*ok_c/len(CASES):.0f}%), "
          f"escalations: {juez_c.escalations}")
    print(f"  tokens: cheap in={cont_c_cheap.in_tokens} + "
          f"expensive in={cont_c_exp.in_tokens}")

    resultado = {
        "casos": len(CASES),
        "flash": {"accuracy": len(aciertos) / len(CASES),
                  "errores": errores,
                  "confianza_errores": (statistics.mean(
                      d["confianza"] for d in errores) if errores else None),
                  "confianza_aciertos": statistics.mean(
                      d["confianza"] for d in aciertos) if aciertos else None,
                  "tokens_in": cont_b.in_tokens},
        "cascada": {"accuracy": ok_c / len(CASES),
                    "escalaciones": juez_c.escalations,
                    "tokens_cheap_in": cont_c_cheap.in_tokens,
                    "tokens_caro_in": cont_c_exp.in_tokens,
                    "detalles": det_c},
        "detalles_flash": det_b,
    }
    with open(os.path.join(ROOT, "experiments", "result2_raw.json"),
              "w", encoding="utf-8") as f:
        json.dump(resultado, f, indent=2, ensure_ascii=False)
    print("Saved to experiments/result2_raw.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
