# How-to: run a night sprint

> 🌐 **English** · [Español](../es/how-to/run-a-night-sprint.md)

Distribute tasks into isolated worktrees, optionally delegate each one to a CLI agent, and get a morning report.

## Basic: pipeline-executed tasks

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

## Delegated: agents with hands

Add an `IAgentProvider` and each subtask becomes a delegation — the agent works **inside the subtask's worktree** (its sandbox), with a hard timeout, process-tree kill on hang, and outputs fenced as untrusted:

```python
from melian.adapters.agents import OpenCodeProvider

sprint = NightSprint(..., agent=OpenCodeProvider(
    binary="opencode", default_model="your-model"),
    agent_timeout_s=900)
```

The agent's exit code decides the subtask's state; a failed agent is isolated (the night continues) and appears in the morning report. See [add an agent adapter](add-an-agent-adapter.md) for the full family.

## Governance you get for free

- Budget splits across subtasks (never exceeds the parent's)
- `agent.started/completed/failed` events in the bus — the drift observer sees delegated work
- Worktree naming is slug-sanitized (natural-language task titles are safe)
