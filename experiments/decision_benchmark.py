"""Planner decision benchmark — hand-labeled BEFORE running.

A real harness question (DivideConquer): given a task, should it be
split into subbranches, or is it atomic? Labels written by the
operator without consulting any model. Only OBVIOUS-label cases
(ambiguous ones are excluded so we don't measure labeler noise).

Configurations measured (real API):
- A: glm5.3 decides everything (expensive baseline)
- B: glm5.3-flash decides everything (cheap)
- C: cascade — flash decides; glm5.3 takes over if confidence < threshold

Metrics: accuracy vs labels, tokens (the non-negotiable truth),
latency. The calibration of the cheap judge's self-reported
confidence is the key unknown: if it discriminates, the cascade wins;
if not, escalation is noise.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from melian.adapters.base import ModelRequest
from melian.adapters.decisions.providers import (
    CascadeDecisionProvider,
    LLMDecisionProvider,
)
from melian.adapters.middleware.frugal import FrugalMode
from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.hermes import HermesProvider

# ---------------------------------------------------------------------------
# Benchmark: labels written BEFORE running anything
# ---------------------------------------------------------------------------

ATOMICAS = [
    "fix the typo on line 42 of utils.py",
    "rename the variable 'tmp' to 'resultado' in parser.py",
    "update the version of requests to 2.32 in requirements.txt",
    "fix the test test_signals.py that fails because of an import",
    "add docstrings to the bestof.py module",
    "change the button color in styles.css",
    "update the copyright year in LICENSE",
    "remove the unused import from night.py",
    "add a type hint to the drain() method",
    "change the default timeout from 600 to 300 seconds",
    "fix the broken link in the README",
    "bump the package version from 0.3.1 to 0.3.2",
    "escape the special character in the validator's regex",
    "translate the login error message to English",
    "update the documentation URL in the header",
    "fix the off-by-one in the history_for() slice",
    "add the 'pricing' entry to the docs glossary",
    "change the middleware order in the test pipeline",
    "raise the rate limiter limit from 10 to 20",
    "format the signals.py file with the repo's formatter",
]

COMPUESTAS = [
    "build a user microservice with auth, CRUD and tests",
    "implement a CI pipeline with lint, tests, build and deploy",
    "design and implement the feature flag system with a panel",
    "add OAuth2 authentication with session management and refresh",
    "build the admin dashboard with CRUD and filters",
    "implement the multi-channel notification system (email, SMS, push)",
    "create the complete E2E test suite for the contracts module",
    "implement the cache layer with invalidation and metrics",
    "add a rate limiting system with per-tenant quotas",
    "implement data import and export in CSV and JSON",
    "build the search engine with indexing and autocomplete",
    "implement the data pipeline with validation and transformation",
    "add pagination, filtering and sorting to all endpoints",
    "implement the audit log system with retention and querying",
    "build the CLI with login, run and report commands",
    "implement multi-tenancy with data isolation",
    "add observability: metrics, traces and alerts to the core",
    "implement the billing module with plans and taxes",
    "build the email template system with variables and previews",
    "migrate the API from REST to GraphQL with resolvers and schema",
]

CASES = [(t, "DIVIDE") for t in COMPUESTAS] + [(t, "ATOMIC") for t in ATOMICAS]

QUESTION = ("Is it worth splitting this software task into independent "
            "subbranches, or is it atomic and should run in one go?")


def buscar_clave() -> str:
    """API key from the environment (OpenAI standard)."""
    return os.environ.get("OPENAI_API_KEY", "")


class TokenCounter:
    """Counts the real tokens a configuration spends."""

    def __init__(self):
        self.in_tokens = 0
        self.out_tokens = 0
        self.calls = 0

    def wrap(self, base_url, key, model):
        contador = self
        provider = HermesProvider(base_url=base_url, api_key=key,
                                   model=model)
        orig = provider.complete

        def counted(request):
            contador.calls += 1
            r = orig(request)
            contador.in_tokens += r.usage.input_tokens
            contador.out_tokens += r.usage.output_tokens
            return r
        provider.complete = counted
        return ProviderPipeline(provider)


def evaluar(juez, etiqueta_regexp, casos=CASES):
    aciertos = 0
    latencias = []
    por_dato = []
    for tarea, etiqueta in casos:
        t0 = time.time()
        d = juez.choose(state=f"Task: {tarea}", question=QUESTION,
                        options=["DIVIDE", "ATOMIC"])
        latencias.append(time.time() - t0)
        ok = d.answer == etiqueta
        aciertos += ok
        por_dato.append({"tarea": tarea[:50], "esperado": etiqueta,
                         "obtenido": d.answer, "ok": ok,
                         "confianza": round(d.confidence, 3),
                         "decidido_por": d.decided_by})
    n = len(casos)
    return {
        "accuracy": aciertos / n,
        "latencia_mediana_s": sorted(latencias)[n // 2],
        "detalles": por_dato,
    }


def main():
    key = buscar_clave()
    base = "https://api.your-endpoint.example/v1"
    if not key:
        print("NO API KEY — cannot measure")
        return 1

    resultados = {}

    # A: glm5.3 decides everything (expensive baseline)
    print("A: glm5.3 (expensive baseline)...", flush=True)
    cont_a = TokenCounter()
    juez_a = LLMDecisionProvider(
        pipeline=cont_a.wrap(base, key, "glm5.3"), judge_name="expensive")
    resultados["A_glm53"] = evaluar(juez_a, "A")
    resultados["A_glm53"]["tokens"] = {
        "in": cont_a.in_tokens, "out": cont_a.out_tokens,
        "calls": cont_a.calls}

    # B: glm5.3-flash decides everything (cheap)
    print("B: glm5.3-flash (cheap)...", flush=True)
    cont_b = TokenCounter()
    juez_b = LLMDecisionProvider(
        pipeline=cont_b.wrap(base, key, "glm5.3-flash"), judge_name="cheap")
    resultados["B_flash"] = evaluar(juez_b, "B")
    resultados["B_flash"]["tokens"] = {
        "in": cont_b.in_tokens, "out": cont_b.out_tokens,
        "calls": cont_b.calls}

    # C: cascade (flash -> glm5.3 if confidence < 0.75)
    print("C: cascade (flash, threshold 0.75)...", flush=True)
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
    resultados["C_cascada"] = evaluar(juez_c, "C")
    resultados["C_cascada"]["tokens"] = {
        "cheap": {"in": cont_c_cheap.in_tokens,
                  "out": cont_c_cheap.out_tokens,
                  "calls": cont_c_cheap.calls},
        "expensive": {"in": cont_c_exp.in_tokens,
                      "out": cont_c_exp.out_tokens,
                      "calls": cont_c_exp.calls}}
    resultados["C_cascada"]["escalations"] = juez_c.escalations

    print(json.dumps({k: {kk: vv for kk, vv in v.items()
                          if kk != "detalles"}
                      for k, v in resultados.items()}, indent=2))

    # calibration of the cheap judge: does its confidence discriminate?
    b = resultados["B_flash"]["detalles"]
    conf_ok = [d["confianza"] for d in b if d["ok"]]
    conf_mal = [d["confianza"] for d in b if not d["ok"]]
    resultados["calibracion_flash"] = {
        "confianza_media_aciertos": (sum(conf_ok) / len(conf_ok)
                                     if conf_ok else None),
        "confianza_media_errores": (sum(conf_mal) / len(conf_mal)
                                    if conf_mal else None),
    }
    print("Flash calibration:", resultados["calibracion_flash"])

    with open(os.path.join(ROOT, "experiments", "result_raw.json"),
              "w", encoding="utf-8") as f:
        json.dump(resultados, f, indent=2, ensure_ascii=False)
    print("Saved to experiments/result_raw.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
