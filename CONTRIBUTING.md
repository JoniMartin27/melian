# Contributing to Melian

> 🌐 **English** · [Español](CONTRIBUTING.es.md)

Thanks for considering a contribution.

## First time here?

1. **Read the [README](README.md)** — especially the Quickstart: five minutes to see the full contract cycle running without API keys.
2. **Run the suite**: `pip install -e ".[test]" && pytest` — 414 tests, zero dependencies, ~90 seconds.
3. **Skim [AGENTS.md](AGENTS.md)** — written for AI agents but it explains the spirit of the repo to any contributor.
4. **Pick something**: browse open issues; small, well-scoped ones are the best entry point. For bigger changes, open an issue first.
5. **PR flow**: feature branch from `main` → tests green → CI green → PR with a clear description.

## What we don't accept

- **Copied code.** Melian is 100% original by design: ideas from open source are welcome and get cited in an ADR; code does not. If a PR borrows implementation, it will be declined — say where the idea comes from instead.
- **Tests that don't test**, or that depend on absolute paths, your machine's environment, or a live network. The suite runs green on a fresh CI machine with no credentials.
- **New runtime dependencies.** Zero-dependency stdlib is a core design decision, not an accident. Proposals that add imports outside the standard library need a very strong case (an ADR).

## Conventions

- Python 3.10+, stdlib only in `melian/` (the package) — test tooling may use pytest.
- New modules: tests first, docstrings following the existing structure (what it does, typical use, design notes).
- Architecture decisions land as ADRs in `docs/adr/` — if your change contradicts one, your PR must propose the replacement ADR.
- Every commit should keep the suite green; CI is the gate.

## Questions?

Open an issue with the `question` label. English or Spanish, both fine.
