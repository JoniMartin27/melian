#!/usr/bin/env python3
"""DivideConquer E2E demo with a real LLM planner.

The planner is glm5.3 via the OpenAI-compatible adapter: it decides
whether a task splits and into which subbranches. The worker and the
merger are toys — the point is watching the LLM plan the tree inside
the governed engine (budget split per level, bounded depth,
everything audited on the bus).

Without an API key available, it skips with a clear message (CI, no
network).
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from melian.adapters.base import ModelRequest
from melian.adapters.providers.openai_compat import OpenAICompatProvider
from melian.core.bus import EventBus
from melian.core.divide_conquer import (
    DivideConquer,
    DivideConquerConfig,
    Task,
)


def buscar_clave() -> tuple:
    """API key and base URL from the environment (OpenAI standard)."""
    clave = os.environ.get("OPENAI_API_KEY", "")
    base = os.environ.get("OPENAI_BASE_URL", "https://your-endpoint.example/v1")
    return clave, base


def hacer_planner(provider) -> "callable":
    """LLM planner: task -> [] or a list of subbranches.

    Closed prompt: either ATOMIC or JSON. The engine does not
    trust: tolerant parsing and a subbranch cap (standard sanity).
    """
    def planner(task: Task) -> list:
        respuesta = provider.complete(ModelRequest(
            system=("You are a software task planner. Decide whether the "
                    "task is atomic (it runs in one go) or whether it is "
                    "worth splitting into independent subbranches. Answer "
                    "EXACTLY in one of these forms: the word ATOMIC, or a "
                    "JSON array of 2 to 4 short strings with the "
                    "subbranches. Nothing else, no markdown."),
            prompt=f"Task: {task.purpose}"))
        texto = respuesta.text.strip()
        if "ATOMICA" in texto.upper()[:20] or "ATOMIC" in texto.upper()[:20]:
            return []
        # extract the JSON array even if it carries noise
        m = re.search(r"\[.*\]", texto, re.S)
        if not m:
            return []
        try:
            ramas = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
        ramas = [str(r) for r in ramas if str(r).strip()][:4]  # sanity cap
        return [Task(purpose=r) for r in ramas] if len(ramas) >= 2 else []
    return planner


def main() -> int:
    clave, base = buscar_clave()
    if not clave:
        print("NO API KEY: demo skips (it does not depend on the network). "
              "Export the environment variable to see it live.")
        return 0

    # planner in the flash class: a MEASURED recommendation
    # (experiments/RESULT.md: 100% accuracy with the fewest tokens;
    # the divide decision does not need the expensive model)
    provider = OpenAICompatProvider(
        base_url=base, api_key=clave, model="glm5.3-flash")
    bus = EventBus()
    dc = DivideConquer(
        planner=hacer_planner(provider),
        worker=lambda t: f"OK({t.purpose[:40]})",
        merger=lambda rs: {
            "ramas": len(rs),
            "sanas": sum(1 for r in rs if r.ok),
            "fusion": [r.value for r in rs if r.ok]},
        bus=bus,
        config=DivideConquerConfig(max_depth=2, min_budget=10))

    resultado = dc.solve(
        Task(purpose="build a user microservice with auth, CRUD and "
                     "tests"), budget=100, root_id="C-DEMO")

    print("=== RESULT ===")
    print("ok:", resultado.ok)
    if isinstance(resultado.value, dict):
        print(json.dumps(resultado.value, ensure_ascii=False, indent=2)[:400])
    else:
        print(str(resultado.value)[:200])

    print("\n=== AUDITED TREE (dc.* on the bus) ===")
    for e in bus._history:
        if e.type_.startswith("dc."):
            print(f"  {e.type_:20s} {e.contract_id:28s} {e.payload}")
    return 0 if resultado.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
