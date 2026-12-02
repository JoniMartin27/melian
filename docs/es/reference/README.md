# Referencia

> 🌐 [English](../../reference/README.md) · **Español** — la versión inglesa es la autoritativa

Descripción técnica, seca y completa. La fuente autoritativa para cada módulo es su docstring (siguen una estructura fija: qué hace, uso típico, notas de diseño); este índice mapea la superficie.

## Núcleo (`melian/core/`)

| Módulo | Qué | API clave |
|---|---|---|
| `smc.py` | ciclo de vida de los contratos | `Contract`, `StateMachine` (approve/complete/fail/pause), `fingerprint`, `Postcondition` |
| `bus.py` | event sourcing | `EventBus` (emit/subscribe), `persist_bus`/`restore_bus`, `rotate_bus`/`restore_all` |
| `executor.py` | el bucle de trabajo | `ContractExecutor.run(steps, checkpoint_every)`, manejadores de señales humanas |
| `runner.py` | acciones gobernadas | `GovernedRunner.action(name, fn, contract_id)`, detector de bloqueo (`max_consecutive_failures`, `window_size`, `failure_ratio`, `success_validator`), `StuckError` |
| `policy.py` | política declarativa | `PolicyEngine`, allow/deny/require_approval, `PolicyDenied`, `NeedsApproval` |
| `sentinel.py` | freno de presupuesto | `BudgetLedger` (charge/spent_for/extend), `BudgetSentinel`, `BudgetExhausted` |
| `signals.py` | señales humanas | `SignalInbox` (leave/drain/confirm; CAS+lease), `EffectLog` (WAL, cuarentena, resolve), `InDoubtSignal` |
| `night.py` | sprints nocturnos | `NightSprint.run(parent, tasks)`, `NightReport.morning_report()` |
| `orchestrator.py` | subcontratos dinámicos | `SubagentOrchestrator.spawn(purpose)`, `OrchestratorConfig` (spawn_budget, max_depth, retry) |
| `divide_conquer.py` | descomposición recursiva | `DivideConquer(planner, worker, merger)`, `DivideConquerConfig` (max_depth, min_budget) |
| `mailbox.py` | correo entre contratos | `ContractMailbox` (subscribe/send/receive), `MailboxMessage` |
| `decisions.py` | juicios tipados | `IDecisionProvider` (choose/bool), `Decision` |
| `costs.py` | contabilidad de costes | `PriceBook` (get/set/ensure), `CostLedger` (record/summary/close_contract), `ContractCosts.render()` |
| `checkpoints.py` | checkpoints sombra | `ShadowCheckpointer.checkpoint/rewind/list_checkpoints` |
| `commands.py` | permisos de comandos | `parse_command`, `CommandMatcher` (allow/deny/allowed), `too_permissive` |
| `taint.py` | cerco de contenido no confiable | `mark_untrusted`, `is_untrusted`, `clean_untrusted` |
| `platform.py` | superficie HTTP | `HarnessServer.start/stop/url` — GET /health /events /contracts/{id}; POST /signals /contracts |
| `bestof.py` | best-of-N | `BestOfN.run/pick`, `ExecutionAttempt` |
| `release.py` | puertas de fase | Alpha→Validación→Producción, `ReceiptChain` (a prueba de manipulación) |
| `chm.py` | domo de contexto | contexto acotado, presupuestos por fuente, errores de desbordamiento con desglose |

## Adaptadores (`melian/adapters/`)

| Familia | Interfaz | Implementaciones |
|---|---|---|
| Modelos | `IModelProvider` | `OpenAICompatProvider` (cualquier endpoint compatible con OpenAI), `HermesProvider` (delgado), `StubProvider` (tests) |
| Agentes | `IAgentProvider` | `OpenCodeProvider`, `CodexProvider`, `ClaudeCodeProvider`, `CopilotProvider` — `agents/runner.py` compartido (kill del árbol de procesos, stdin cerrado) |
| Juicios | `IDecisionProvider` | `LLMDecisionProvider` (cualquier modelo como juez), `CascadeDecisionProvider` (escalado por confianza) |
| Middleware | pipeline | `BudgetSentinel`, `FrugalMode`, `CostRecorder` |

Soporte: `melian/govern.py` (CLI gobernada, `melian-govern`), `melian/observers/` (`Watchtower`, `WatchtowerDaemon`), `melian/validators/framework.py` (`ValidationFramework`, `Evidence`, criterios multi-fuente).
