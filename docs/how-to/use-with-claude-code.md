# How-to: Melian and Claude Code

> 🌐 **English** · [Español](../es/how-to/use-with-claude-code.md)

There are **two directions** of integration, and they serve different needs:

1. **Melian governs Claude Code** — Claude Code is a *worker* inside the
   harness: Melian creates the contract, the budget, the worktree, and
   delegates the task to `claude -p`.
2. **Claude Code uses Melian** — Claude Code is your daily agent and you want
   its risky commands to leave an audit trail: wrap them with the
   `melian-govern` CLI, or install the Melian subagent.

---

## 1. Melian governs Claude Code (Claude Code as the worker)

**You already have Claude Code logged in with your Anthropic account?** Then
it is just this — no shim, no environment variables:

```python
from melian.adapters.agents import ClaudeCodeProvider
from melian.adapters.agents.base import AgentTask

agent = ClaudeCodeProvider()          # uses your existing claude login
result = agent.run(AgentTask(
    prompt="Add docstrings to melian/core/bestof.py",
    cwd="worktrees/C-0001",           # the contract's worktree = its sandbox
    timeout_s=900.0,
))
print(result.ok, result.output[:200])
```

What Melian adds around it: the task runs inside the contract's worktree
(`cwd`), with a finite timeout, a full process-tree kill on timeout (no
orphans, no stdin hangs), and `agent.started/completed/failed` events on the
audit bus.

Your Claude Code login and model selection work as usual. Use
`ClaudeCodeProvider(default_model="sonnet")` to pin a model, and see the
[adapters guide](../AGENT-ADAPTERS.md) for `permission_mode` and
`allowed_tools`.

**No Anthropic credentials?** If you want Claude Code to run against an
OpenAI-compatible endpoint instead, that is what the
[AnthropicShim](claude-via-openai-endpoints.md) is for — a separate route,
not a requirement.

## 2. Claude Code uses Melian (Melian as the guardrail)

You work *inside* Claude Code every day and want governance without changing
your workflow. Two options, from lightest to strongest.

### 2a. The `melian-govern` CLI (zero setup)

Wrap any risky command; its events land on a persistent, auditable bus:

```bash
pip install melian                      # or: pip install -e . from a clone

melian-govern --contract C-DEPLOY-1 --action "deploy" \
    --bus .melian/bus.jsonl -- ./deploy.sh
```

```jsonl
{"type": "action.started", "contract_id": "C-DEPLOY-1", "agent_id": "you", ...}
{"type": "action.completed", "contract_id": "C-DEPLOY-1", "action": "deploy", ...}
```

Tell Claude Code to use it by adding one line to your project's
`CLAUDE.md`/`AGENTS.md`:

```markdown
## Governed commands
Wrap every deploy, push, migration or deletion command with melian-govern:
  melian-govern --contract <ID> --action "<name>" --bus .melian/bus.jsonl -- <command>
```

### 2b. The Melian subagent (recommended)

Copy [`examples/claude-code/melian-govern.md`](../../examples/claude-code/melian-govern.md)
into your project as `.claude/agents/melian-govern.md`. Claude Code can then
delegate any risky operation to a specialized subagent that knows the
governance rules — contract IDs, what must always be wrapped, and how to
report from the bus:

```
> use the melian-govern subagent to run the database migration
```

The subagent wraps the command, records the events, and returns the audit
trail. You keep working in Claude Code; everything governed lands on the bus.

---

## Which direction do I need?

| You want... | Use |
|---|---|
| Agents executing long contracts with budgets and postconditions | Direction 1 (Melian governs) |
| Your daily Claude Code to leave an audit trail on risky ops | Direction 2 |
| Both | They compose: a night sprint can delegate to a Claude Code that itself wraps commands with `melian-govern` |
