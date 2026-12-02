> 🌐 [English](../../how-to/run-a-night-sprint.md) · **Español** — la versión inglesa es la autoritativa

# How-to: ejecutar un sprint nocturno

Reparte tareas en worktrees aislados, delega opcionalmente cada una a un agente CLI, y recibe un informe matutino.

## Básico: tareas ejecutadas por el pipeline

```python
from melian.core.night import NightSprint
from melian.core.signals import SignalInbox
from melian.core.smc import Contract, Effect, Postcondition

parent = Contract(
    contract_id="C-NIGHT", purpose="docs sprint",
    scope_paths=("./",), allowed_effects=(Effect.READ, Effect.WRITE),
    allowed_commands=("true",), forbidden_effects=(Effect.PUBLISH,),
    budget_effects=60, expires_at="…+4h…",
    postconditions=(Postcondition(id="ok", description="ok",
                                  check_command="true"),))

sprint = NightSprint(
    repo_path=".", bus_path=".melian/night.jsonl",
    inbox=SignalInbox(".melian/inbox.jsonl"),
    worktree_root=".melian/worktrees", interval_s=30.0)
report = sprint.run(parent=parent,
                    tasks=("document smc", "document bus"),
                    steps_per_task=3)
print(report.morning_report())   # what the human reads at dawn
```

## Con delegación: agentes con manos

Añade un `IAgentProvider` y cada subtarea se convierte en una delegación — el agente trabaja **dentro del worktree de la subtarea** (su sandbox), con timeout duro, kill del árbol de procesos si se cuelga y salidas cercadas como no confiables:

```python
from melian.adapters.agents import OpenCodeProvider

sprint = NightSprint(..., agent=OpenCodeProvider(
    binary="opencode", default_model="your-model"),
    agent_timeout_s=900)
```

El código de salida del agente decide el estado de la subtarea; un agente fallido queda aislado (la noche continúa) y aparece en el informe matutino. Ver [añadir un adaptador de agentes](add-an-agent-adapter.md) para la familia completa.

## Gobernanza que consigues gratis

- El presupuesto se reparte entre subtareas (nunca supera el del padre)
- Eventos `agent.started/completed/failed` en el bus — el observador de deriva ve el trabajo delegado
- El nombre del worktree se sanea como slug (los títulos de tarea en lenguaje natural son seguros)
