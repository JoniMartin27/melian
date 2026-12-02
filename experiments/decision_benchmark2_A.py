"""Benchmark-2, final piece: glm5.3 ALONE on the subtle cases (A2).

Completes the benchmark-2 comparison: without this we don't know
whether the cascade matches the expensive baseline at lower cost or
not.
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from melian.adapters.decisions.providers import LLMDecisionProvider
from experiments.decision_benchmark import TokenCounter, buscar_clave
from experiments.decision_benchmark2 import CASES, QUESTION, evaluar


def main():
    key = buscar_clave()
    base = "https://api.your-endpoint.example/v1"
    cont = TokenCounter()
    juez = LLMDecisionProvider(
        pipeline=cont.wrap(base, key, "glm5.3"), judge_name="expensive")
    print(f"A2: glm5.3 on {len(CASES)} subtle cases...", flush=True)
    det = evaluar(juez, CASES)
    ok = sum(1 for d in det if d["ok"])
    print(f"glm5.3: {ok}/{len(CASES)} ({100*ok/len(CASES):.0f}%) "
          f"| tokens in={cont.in_tokens} out={cont.out_tokens}")
    with open(os.path.join(ROOT, "experiments", "result2_A_raw.json"),
              "w", encoding="utf-8") as f:
        json.dump({"accuracy": ok / len(CASES),
                   "tokens_in": cont.in_tokens,
                   "tokens_out": cont.out_tokens,
                   "detalles": det}, f, indent=2, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
