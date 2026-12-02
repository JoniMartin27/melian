# The agent family — `IAgentProvider`

> 🌐 **English** · [Español](es/AGENT-ADAPTERS.md)

> Status: **Alpha** · Melian harness docs

## Why two adapter families

The harness distinguishes two kinds of workers, and they are not managed the same way:

| | `IModelProvider` | `IAgentProvider` |
|---|---|---|
| **What it is** | A brain without hands | A complete worker |
| **What it does** | `complete(prompt) -> text` | `run(task) -> effect` |
| **Reads/writes files** | No | Yes |
| **Runs commands** | No | Yes |
| **Examples** | glm5.3, deepseek-v4, qwen4-max (OpenAI-compatible APIs) | OpenCode, Claude Code, Codex, Copilot CLI |

**In one sentence:** to a model you ask *what would you do?*; to an agent with hands you say *do it*. The harness is the management layer: contracts, budget, checkpoints, and validation for both.

## The interface

```python
from melian.adapters.agents.base import AgentTask, IAgentProvider

class MyAgent(IAgentProvider):
    name = "my-agent"

    def run(self, task: AgentTask) -> AgentRunResult:
        ...  # executes the task and returns the result with evidence

    def capabilities(self) -> AgentCapabilities:
        ...
```

**`AgentTask`** — what, where, with what, and for how long:

| Field | Meaning | Governance |
|---|---|---|
| `prompt` | The task in natural language | The contract spec reduces to this |
| `model` | The agent's model (e.g. `nan/glm5.3-flash`) | Selection via configuration, not code |
| `cwd` | Working directory | **The contract's worktree — its file sandbox** |
| `timeout_s` | Execution cap (default 600s) | **Always finite: no eternal loops** |
| `session` | Previous session id | Resumability across checkpoints |
| `env` | Environment variables | Clean credentials — kept out of the prompt and the bus |

**`AgentRunResult`** — `ok` (the agent process's exit status), `output`, `exit_code`, `session`, `raw`.

> **Important:** `ok=True` does NOT mean the work is valid — it means the agent finished without error. **Validity** is decided by the contract's postconditions executed against the *effect* (files, diff, checks). Never trust what the agent *says* it did.

## The governance model

The harness does not try to control the agent from the inside (impossible with CLI agents); it controls it through the **environment**:

1. **File sandbox**: the task's `cwd` is the subcontract's worktree. The agent can only break ITS copy of the repository.
2. **Time**: a mandatory finite `timeout_s` — an agent stuck in a loop dies on its own.
3. **Secrets**: credentials travel in `env`, never in the prompt (they never end up in logs, the bus, or the agent's session history).
4. **Visibility**: every delegation emits `agent.started` / `agent.completed` / `agent.failed` on the bus — the Watchtower sees delegated work the same as internal work.
5. **Validation by effect**: postconditions run against the worktree on completion. The result that matters is the diff, not the text.
6. **Isolation**: a failing agent brings down ITS subcontract, not the night (`NightSprint` keeps going with the remaining tasks).

## Included adapters and their status

| Adapter | CLI / mode | Status | Evidence |
|---|---|---|---|
| `OpenCodeProvider` | `opencode run` (headless) | **SUPPORTED** | Real canary E2E (2026-12-01): edited a file in a sandbox via nan/glm5.3-flash; failure E2E with the real binary |
| `CodexProvider` | `codex exec` (`-C`, `-s workspace-write`) | **SUPPORTED** | Real canary E2E (2026-12-01): created a file via nan/glm5.3-flash using the `responses` API of an OpenAI-compatible endpoint; see note on bwrap |
| `ClaudeCodeProvider` | `claude -p` (`--allowedTools`, `--permission-mode`) | **SUPPORTED** (via `AnthropicShim`) | Real canary E2E (2026-12-01): edited a file using glm5.3-flash from an OpenAI-compatible endpoint through the shim — no Anthropic credentials |
| `CopilotProvider` | `copilot -p` (`--allow-all-tools`, `--no-ask-user`) | **UNVERIFIED** | No canary: requires GitHub Copilot authentication. Same as above |

> **The canary rule**: without a canary passed against the real binary, the status is UNVERIFIED — never SUPPORTED by affinity. Install the CLI, authenticate, and run the canary (create a trivial file in a temp dir) before using it in a real night.

**Codex/bwrap note**: Codex's `workspace-write` sandbox uses `bwrap` (Linux namespaces) — it fails on WSL/containers without namespace permissions. In those environments the canary used `danger-full-access` **inside the harness worktree** (the real sandbox is then the worktree, not bwrap). On CI/normal machines, `workspace-write` is the correct default.

**Codex/models note**: Codex 0.172+ only speaks the `responses` API (`wire_api = "responses"`). Any OpenAI-compatible endpoint that also implements `/v1/responses` works as a Codex model provider via `$CODEX_HOME/config.toml` (`model_providers.<name>` with `base_url` and `env_key`).

**Claude/shim note**: Claude Code speaks ONLY the Anthropic dialect (`/v1/messages`). For OpenAI-only endpoints there is `AnthropicShim` (`melian/adapters/agents/anthropic_shim.py`): a stdlib local proxy that translates request, response, SSE streaming **and the full tool loop** (schemas, tool_use, tool_result). Usage: start the shim, and in the task's `env` set `ANTHROPIC_BASE_URL=<shim url>`, a non-empty `ANTHROPIC_AUTH_TOKEN`, and `ANTHROPIC_CUSTOM_MODEL_OPTION=<model>` (it bypasses the CLI's catalog validation). Details caught by the canary: the path arrives with a query string (`?beta=true`), the prompt must be glued to `-p` (`--allowedTools` is variadic and would swallow it), and without `--allowedTools` Write gets blocked.

**Runner/stdin note**: the shared runner closes the agent's stdin (`DEVNULL`). A CLI that reads additional stdin ("Reading additional input from stdin...") would hang forever with a live inherited stdin — a real finding from the Codex canary, covered by a regression test.

### Included adapter: OpenCode

```python
from melian.adapters.agents.opencode import OpenCodeProvider

agent = OpenCodeProvider(
    binary="opencode",              # or the full path
    default_model="nan/glm5.3",     # provider/model format
)
result = agent.run(AgentTask(
    prompt="Add docstrings to the melian/core/bestof.py module",
    cwd="worktrees/C-NIGHT.1",      # the subcontract's worktree
    timeout_s=900.0,
))
```

- **Injectable runner**: tests and CI run with a fake runner (no binary, no network); the real runner is `subprocess` with an argument list — **no shell**, injection impossible.
- **Model config**: OpenCode connects to any OpenAI-compatible endpoint via its `opencode.json` (`@ai-sdk/openai-compatible`), with the key in the deploy config, not in the code.
- **Verified canary** (2026-12-01): OpenCode v2.4.3 + `nan/glm5.3-flash` edited a real file in a sandbox through this adapter.

### Nightly delegation

`NightSprint(agent=agent)` delegates each subcontract to the agent: the child's worktree as `cwd`, its own timeout, events on the bus, and isolated failures. Without `agent`, the sprint works as always with the model pipeline.

## Available adapters

```python
from melian.adapters.agents import (
    ClaudeCodeProvider,   # claude -p
    CodexProvider,        # codex exec
    CopilotProvider,      # copilot -p
    OpenCodeProvider,     # opencode run
)

# all share the runner with process-tree kill and closed stdin:
agent = CodexProvider(binary="codex", default_model="gpt-6.2-sol")
r = agent.run(AgentTask(prompt="...", cwd=worktree, timeout_s=900))
```

- `CodexProvider(sandbox="workspace-write")` — Codex's sandbox coincides with the contract worktree; `read-only` for analysis-only tasks.
- `ClaudeCodeProvider(permission_mode="acceptEdits")` — edits yes, interactive prompts no.
- `CopilotProvider()` — `--allow-all-tools --no-ask-user`: the agent works without pauses; the real sandbox remains the worktree.

## How to add a new adapter

1. **Create `melian/adapters/agents/<name>.py`** with an `IAgentProvider` class:
   - `run(task)` builds the CLI command in **headless/non-interactive** mode (e.g. `codex exec`, `claude -p`, `copilot --allow-all-tools ...`) with `cwd=task.cwd` and `timeout_s=task.timeout_s`.
   - **Injectable runner** as a constructor parameter: `(argv, cwd, timeout_s, env) -> (stdout, exit_code)`. No shell; argv as a list.
2. **Tests** (`tests/adapters/test_<name>.py`): command built correctly, `cwd`/`timeout`/`env` travel through, exit codes map to `ok`, a malicious prompt travels as a single argv, huge output bounded. Shell copied from `test_opencode.py`.
3. **Real canary** against the actual binary before declaring `SUPPORTED` .
4. **CLI canary**: a trivial task ("create a file with content X") in a temp directory — validates installation, credentials, and the full path.
5. **Document** the canary evidence in `support_status()` and add the adapter to this document.

## References

- Interface: `melian/adapters/agents/base.py`
- OpenCode: `melian/adapters/agents/opencode.py` · tests: `tests/adapters/test_opencode.py`
- Nightly delegation: `melian/core/night.py` (`_run_delegated`) · tests: `tests/core/test_night_agent.py`
- Reference ideas: worktree-per-task isolation and human-readable reports are core patterns across the corpus (arXiv 2609.00006).


---

# Subcontract orchestration

## Dynamic spawn — `SubagentOrchestrator`

An ACTIVE contract can spin up subcontracts **mid-execution** (not just `NightSprint`'s declared fan-out):

```python
from melian.core.orchestrator import (OrchestratorConfig,
                                    SubagentOrchestrator)

orch = SubagentOrchestrator(parent=active, bus=bus, worker=my_worker,
    config=OrchestratorConfig(spawn_budget=30,   # reserve per spawn
                              max_depth=1,       # nesting depth
                              retry_max=2,       # extra retries on failure
                              retry_backoff_s=1.0))
r = orch.spawn(purpose="analyze module X")
# r.ok, r.contract_id ("C-P.1"), r.attempts, r.detail
```

**Rules:** budget reserved while the child runs and **released on completion** (success or failure — no leaks); bounded depth (`max_depth`, no infinite recursion); isolated failure (a dead child does not bring down the parent); everything audited (`subagent.spawned/retry/completed/failed`).

The `worker` is interchangeable: a model pipeline, a CLI agent, or pure code.

## RetryPool

`retry_max` extra retries after the initial attempt, with linear backoff and **per-attempt cost** taken from the child's pool: budget and retries drain together. Each retry emits `subagent.retry` with its reason.

## Communication between contracts — `ContractMailbox`

Subcontracts stay isolated; talking is **opt-in**:

```python
from melian.core.mailbox import ContractMailbox

mb = ContractMailbox(bus=bus)
mb.subscribe("C-A")            # C-A accepts mail (opt-in)
mb.send(from_id="C-B", to_id="C-A", body={"status": "ready"})
for msg in mb.receive("C-A"):  # receiving is destructive
    ...
```

Without a subscription there is no delivery (isolation preserved), but the attempt is audited. Messages are bus events (`mail.sent/delivered/received`) → auditable, with dedupe by `message_id`, and the inbox is **rebuildable from the persisted bus** after a restart.


---

# Divide and conquer — `DivideConquer`

The principle for scaling agentic work: a large task is **recursively decomposed** into subbranches, each subbranch runs with **its share of the tree's budget**, and the results are **merged**.

```python
from melian.core.divide_conquer import (DivideConquer,
                                     DivideConquerConfig, Task)

dc = DivideConquer(
    planner=my_planner,   # task -> [] (atomic) | [subtasks]
    worker=my_worker,     # leaf -> value (code, model, CLI agent)
    merger=my_merger,     # [BranchResult] -> merged value
    bus=bus,
    config=DivideConquerConfig(max_depth=2,   # division levels
                              min_budget=10)) # never split into dead branches

r = dc.solve(Task(purpose="build module X"), budget=100,
             root_id="C-ROOT")
# r.ok, r.value — and the whole tree audited (dc.divided/conquered/merged)
```

**Tree governance:** budget split per level and never exceeded; `min_budget` fails closed (if splitting would leave branches below the minimum, the task is NOT divided — a fat leaf beats dead branches, and the reason is audited); bounded depth (`max_depth`); branch failures isolated (they reach the merger as `BranchResult(ok=False)` and the merge decides); branch IDs that reflect the path (`C-ROOT.1.2`).

**Everything pluggable:** the planner can be a rule, a heuristic, or an LLM — `examples/demo_divide_conquer.py` shows glm5.3 actually planning: it split "user microservice" into auth/CRUD/tests, subdivided auth into registration/login/JWT, and one branch stayed a leaf due to insufficient budget (fail-closed observable on the bus).


---

# Cost accounting

**The non-negotiable rule:** every call to a model leaves an `llm.call` event on the bus with the **real model, provider, and tokens** (`input_tokens`, `output_tokens`). This depends on no tables and no network — it is the system's truth.

**The cost in currency is a transparent approximation**, computed from the `PriceBook`:

```python
from melian.core.costs import PriceBook, CostLedger
from melian.adapters.middleware.cost_recorder import CostRecorder

pb = PriceBook(path="prices.json", bus=bus)   # persisted and editable
pb.set("glm5.3", input_per_m=0.5, output_per_m=1.5)   # USD/M tokens
ledger = CostLedger(bus=bus, pricebook=pb)

pipeline = ProviderPipeline(provider,
    CostRecorder(ledger, model="glm5.3", provider="nan"))
```

- **Unknown model**: it self-registers with a default price **marked `approximate`** and emits `pricing.unknown` (once) telling you where to edit the price — precision is never invented.
- **Editable**: `pb.set(...)` with `source="manual"` turns the price exact; the summary stops saying "approx.".
- **Contract closing**: `ledger.close_contract(id)` emits `contract.costs` with a per-model breakdown, and `ledger.summary(id).render()` gives the human-readable report: calls, in/out tokens, cost per model and provider.

Real example (glm5.3 via nan, manual prices):
```
Cost of C-DEMO-COSTE: 1 calls, 86 tokens in / 519 out, 0.000821 USD
  - glm5.3 [nan-hermes] 1 calls, 86/519 tokens, 0.000821
```

> Internet price auto-discovery is *best-effort* by design: the reliability of finding an LLM's price is not controllable, so what is guaranteed is the default approximation (marked as such) and manual editing as the path to precision.
