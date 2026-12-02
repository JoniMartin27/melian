# AGENTS.md

Instructions for AI agents (and useful context for human contributors) working in this repository.

## What this repo is

Melian is an agentic harness: it turns delegated AI development work into **executable contracts** — units of work with a lifecycle, a budget, and verifiable acceptance criteria. Core abstractions: `Contract`, the event `Bus`, the governed `Runner`, and three adapter families (models, CLI agents, typed decision judges).

## Non-negotiables

1. **Zero runtime dependencies.** `melian/` imports only from the Python standard library. Test tooling may use pytest.
2. **100% original code.** Ideas from other projects are welcome and must be cited in an ADR (`docs/adr/`); copied code is never accepted.
3. **The suite is the contract.** Every commit keeps `pytest` green (419+ tests). CI is the gate for merges to `main`.
4. **No secrets or environment-specific paths** in code, tests or docs. Credentials come from environment variables; tests never require a live network.
5. **Fail-closed everywhere.** Governance features (policy, budget, permissions) deny by default. Never weaken this to make a test pass.

## Working in the repo

- Install: `pip install -e ".[test]"`; run: `pytest`.
- Layout: `melian/` (package) · `tests/` (mirrors package) · `examples/` · `experiments/` (benchmarks with raw data) · `docs/` (Diátaxis: tutorial / how-to / reference / explanation) · `docs/es/` (Spanish mirror of docs/) · `melian/govern.py` (governed CLI: `melian-govern`).
- New modules: write tests first, follow existing docstring structure (what it does, typical use, design notes).
- Docs: if your change alters behavior documented in `docs/`, update the doc in the same PR. English docs are the source of truth; if a `docs/es/` mirror exists for the file you change, update the Spanish mirror in the same PR (or state explicitly in the PR that the mirror is pending).

## Dog-fooding note

The harness can govern its own development work: wrap risky commands with the governed CLI (`melian-govern`) so they land in an audit bus. Optional, but it's the intended usage.
