# Reference

> 🌐 **English** · [Español](../es/reference/README.md)

Dry, complete technical description. The authoritative source for every module is its docstring (they follow a fixed structure: what it does, typical use, design notes); this index maps the surface.

## Core (`melian/core/`)

| Module | What | Key API |
|---|---|---|
| `smc.py` | contract lifecycle | `Contract`, `StateMachine` (approve/complete/fail/pause), `fingerprint`, `Postcondition` |
| `bus.py` | event sourcing | `EventBus` (emit/subscribe), `persist_bus`/`restore_bus`, `rotate_bus`/`restore_all` |
| `executor.py` | the work loop | `ContractExecutor.run(steps, checkpoint_every)`, human-signal handlers |
| `runner.py` | governed actions | `GovernedRunner.action(name, fn, contract_id)`, stuck detector (`max_consecutive_failures`, `window_size`, `failure_ratio`, `success_validator`), `StuckError` |
| `policy.py` | declarative policy | `PolicyEngine`, allow/deny/require_approval, `PolicyDenied`, `NeedsApproval` |
| `sentinel.py` | budget brake | `BudgetLedger` (charge/spent_for/extend), `BudgetSentinel`, `BudgetExhausted` |
| `signals.py` | human signals | `SignalInbox` (leave/drain/confirm; CAS+lease), `EffectLog` (WAL, quarantine, resolve), `InDoubtSignal` |
| `night.py` | night sprints | `NightSprint.run(parent, tasks)`, `NightReport.morning_report()` |
| `orchestrator.py` | dynamic subcontracts | `SubagentOrchestrator.spawn(purpose)`, `OrchestratorConfig` (spawn_budget, max_depth, retry) |
| `divide_conquer.py` | recursive decomposition | `DivideConquer(planner, worker, merger)`, `DivideConquerConfig` (max_depth, min_budget) |
| `mailbox.py` | inter-contract mail | `ContractMailbox` (subscribe/send/receive), `MailboxMessage` |
| `decisions.py` | typed judgments | `IDecisionProvider` (choose/bool), `Decision` |
| `costs.py` | cost accounting | `PriceBook` (get/set/ensure), `CostLedger` (record/summary/close_contract), `ContractCosts.render()` |
| `checkpoints.py` | shadow snapshots | `ShadowCheckpointer.checkpoint/rewind/list_checkpoints` |
| `commands.py` | command permissions | `parse_command`, `CommandMatcher` (allow/deny/allowed), `too_permissive` |
| `taint.py` | untrusted fencing | `mark_untrusted`, `is_untrusted`, `clean_untrusted` |
| `platform.py` | HTTP surface | `HarnessServer.start/stop/url` — GET /health /events /contracts/{id}; POST /signals /contracts |
| `bestof.py` | best-of-N | `BestOfN.run/pick`, `ExecutionAttempt` |
| `release.py` | phase gates | Alpha→Validation→Production, `ReceiptChain` (tamper-evident) |
| `chm.py` | context dome | bounded context, per-source budgets, overflow errors with breakdown |

## Adapters (`melian/adapters/`)

| Family | Interface | Implementations |
|---|---|---|
| Models | `IModelProvider` | `OpenAICompatProvider` (any OpenAI-compatible), `HermesProvider` (thin), `StubProvider` (tests) |
| Agents | `IAgentProvider` | `OpenCodeProvider`, `CodexProvider`, `ClaudeCodeProvider`, `CopilotProvider` — shared `agents/runner.py` (process-tree kill, stdin closed) |
| Judgments | `IDecisionProvider` | `LLMDecisionProvider` (any model as judge), `CascadeDecisionProvider` (confidence escalation) |
| Middleware | pipeline | `BudgetSentinel`, `FrugalMode`, `CostRecorder` |

Supporting: `melian/govern.py` (governed CLI: `melian-govern`), `src/observers/` (`Watchtower`, `WatchtowerDaemon`), `src/validators/framework.py` (`ValidationFramework`, `Evidence`, multi-source criteria).
