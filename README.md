<div align="center">

# Melian

**Preserve, protect, govern: an agentic harness for long-running AI development contracts.**

*Named after Melian, the Maia who wove the Girdle of Melian: a boundary through which nothing passes uninvited — protection without domination.*

![License](https://img.shields.io/badge/license-MIT-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Tests](https://img.shields.io/badge/tests-414_passing-brightgreen)
![Coverage](https://img.shields.io/badge/coverage-97%25-green)
![CI](https://img.shields.io/badge/CI-GitHub_Actions-green)
![Deps](https://img.shields.io/badge/dependencies-0_(stdlib)-green)

*Day/night continuous execution · cost governance with hard brakes · model/CLI/language agnostic*

**[Español](README.es.md)** — README completo en español, con [documentación en español](docs/es/).

</div>

---

## What is this?

An **agentic harness**: the operating system that turns delegated AI development work into **executable contracts** — units of work with a lifecycle, a budget, and verifiable acceptance criteria, executed by agents in day and night sprints under **non-blocking** human supervision and strict cost governance.

**The problem:** delegating medium/long-term work to AI agents today is impractical because there is no formal unit of commitment, cost is unpredictable, human intervention becomes a bottleneck, and every model/CLI switch forces an orchestration rewrite. Melian solves all four.

![Melian demo: a governed contract from drafting to release](assets/demo.gif)

> **Status:** Alpha — maturing through real use. Every design decision is recorded in ADRs; every claim in this README is backed by tests in the repo.

## Quickstart (5 minutes)

**Requirements:** Python 3.10+. **Zero dependencies** — everything is stdlib.

```bash
pip install -e .
python examples/demo_e2e.py        # the full harness cycle, no API keys
pytest                             # 414 tests, ~90s
```

The demo walks the **entire cycle live**: contract with the 6 questions → approval with fingerprint → execution with checkpoints and human signals → budget brake → signed extension → independent validation → release with receipts. All with a deterministic provider (no cost); to use a real model, see [Adapters](#adapters).

### Your first contract in 10 lines

```python
from melian.core.smc import Contract, Effect, Postcondition, StateMachine, fingerprint

contract = Contract(
    contract_id="C-0001",
    purpose="add docstrings to module X",        # 1) why
    scope_paths=("./src/x",),                    # 2) where
    allowed_effects=(Effect.READ, Effect.WRITE),# 3) what it may do
    allowed_commands=("pytest",),                #    exact commands
    forbidden_effects=(Effect.PUBLISH,),        # 4) what it may NEVER do
    budget_effects=50,                           # 5) how much
    expires_at="2026-12-31T23:59:00Z",            #    until when
    postconditions=(Postcondition(               # 6) how we'll know it worked
        id="tests", description="suite green",
        check_command="pytest tests/ -q"),),
)
print(fingerprint(contract))                # the fingerprint a human approves
active = StateMachine().approve(contract)   # DRAFTING -> ACTIVE
```

From there, the harness governs: budget with brakes ([Budget Sentinel](docs/how-to/govern-costs.md)), audited work ([governed CLI](docs/how-to/use-governed-cli.md)), drift observation ([Watchtower](docs/explanation/architecture.md)), unattended nights ([NightSprint](docs/how-to/run-a-night-sprint.md)), and dynamic subtask spawning ([orchestration](docs/explanation/orchestration.md)).

## Why not a framework?

No production agent runtime uses a general-purpose agentic framework — **0 of the 11 harnesses** audited in the source-code study of the field ([arXiv 2609.00006](https://arxiv.org/abs/2609.00006)): not LangChain, not LangGraph, not AutoGen, not Google's own ADK in Gemini CLI. The field runs on hand-rolled loops and deterministic retrieval.

This harness goes further: **zero dependencies, pure stdlib**. The corpus's patterns (event sourcing, policy-as-code with a hard floor, outer verification loops, middleware pipelines, shadow checkpoints, taint fencing) are implemented here from scratch — 100% original code, every borrowed idea cited in an [ADR](docs/adr/).

| | Agentic frameworks | This harness |
|---|---|---|
| Dependency tree | Large | **0 (stdlib only)** |
| Commitment unit | Prompts | **Contracts with lifecycle + fingerprint** |
| Cost control | Token counters | **Budget brakes + signed extensions + per-call accounting** |
| Unattended work | Retry loops | **Night sprints with worktree isolation + drift observer** |
| Validation | Your tests | **Postconditions + independent validation framework** |
| Empirical claims | Benchmarks of others | **[Own experiments, raw data in-repo](experiments/RESULT.md)** |

## Adapters

Three families, all pluggable (that's the agnosticism — swap pieces without touching the core):

**Models** (`IModelProvider`) — any OpenAI-compatible endpoint:

```python
from melian.adapters.providers.openai_compat import OpenAICompatProvider

provider = OpenAICompatProvider(base_url="https://your-api/v1",
                                api_key=os.environ["KEY"],
                                model="any-model-id")
```

**Agents with hands** (`IAgentProvider`) — CLI coding agents, governed (worktree sandbox, hard timeout, process-tree kill, fenced outputs):

```python
from melian.adapters.agents import OpenCodeProvider, CodexProvider, ClaudeCodeProvider

agent = OpenCodeProvider(binary="opencode", default_model="your-model")
result = agent.run(AgentTask(prompt="fix the failing test",
                             cwd="worktrees/C-0001",  # the contract's sandbox
                             timeout_s=900))
```

| Adapter | Status | Evidence |
|---|---|---|
| OpenCode | **SUPPORTED** | Real E2E canary: edited a file in a sandbox via a custom model endpoint |
| Codex | **SUPPORTED** | Real E2E canary: created a file via the responses API |
| Claude Code | **SUPPORTED** | [Use it with Claude Code](docs/how-to/use-with-claude-code.md) — both directions; real E2E canary via [AnthropicShim](docs/how-to/claude-via-openai-endpoints.md) |
| Copilot CLI | UNVERIFIED | Syntax verified against official docs; canary requires interactive login |

**Judgments** (`IDecisionProvider`) — typed decisions (choose / bool) with probabilities for the harness's own micro-decisions (planner, drift, retry), with a measured [confidence cascade](experiments/RESULT.md): cheap judge first, expensive model takes over only when confidence is low — validated empirically, not assumed.

**Support is earned with canaries, never claimed:** an adapter is only `SUPPORTED` after a real canary run leaves evidence.

## Architecture

The seven canonical subsystems (per the field's reference anatomy), all present:

```
smc.py          contract lifecycle: Drafting → Active → Paused → Completed/Failed
                fingerprints, amendments, expiry, postconditions
bus.py          event sourcing — every action auditable, correlatable, rotatable
signals.py      human signals: persistent inbox, transactional drain, WAL, quarantine
executor.py     the loop with checkpoints, HOTL signal application, cost recording
runner.py       governed actions: policy gate + stuck detector (streak & window)
policy.py       declarative policy engine — deny fails closed, approval requires signature
sentinel.py     budget ledger + middleware brake; signed extensions
night.py        NightSprint: fan-out to worktrees, optional agent delegation, morning report
orchestrator.py dynamic subcontracts: budget reservation, depth cap, retry pool
divide_conquer.py recursive task decomposition: budget-split tree, fail-closed min budget
mailbox.py      inter-contract messaging — opt-in, auditable, rebuildable from the bus
decisions.py    typed judgments with probabilities + confidence cascade
costs.py        per-call accounting: model, provider, real tokens, approximate currency
checkpoints.py  shadow snapshots with rewind — restore the exact tree on failure
commands.py     syntax-aware command permissioning (structure, not string prefixes)
taint.py        untrusted-content fencing — agent output never travels raw
platform.py     HarnessServer: the harness addressable over HTTP
bestof.py       best-of-N: run a task N times, keep the best (declared criterion)
worktrees.py    physical git worktree per subtask — real isolation
watchtower.py   drift observer: loops, spend-without-progress → findings
daemon.py       the observer that keeps watching while the night runs
release.py      Alpha → Validation → Production with tamper-evident receipts
framework.py    multi-source validation (tests, agents, scripts, context)
```

Docs are organized by [Diátaxis](https://diataxis.fr): [tutorial](docs/tutorial/) · [how-to guides](docs/how-to/) · [reference](docs/reference/) · [explanation](docs/explanation/).

## Evidence, not claims

- **414 tests, 97% coverage**, CI green on every merge — the suite is the contract
- **Real canaries** for adapters (see table above), with the infrastructure to reproduce them
- **[Own experiments with raw data](experiments/RESULT.md)**: the decision-cascade benchmark (230 real API calls, two designs, including a negative result reported honestly)

## Status

**Alpha** — feature-complete for its core scope; heading toward the Validation phase (independent review, external canaries) before any 1.0.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) — including the flow for external contributors (first time? there's a 5-step path).

## License

[MIT](LICENSE)
