# How-to: add an agent adapter

> 🌐 **English** · [Español](../es/how-to/add-an-agent-adapter.md)

The complete guide lives in [AGENT-ADAPTERS.md](../AGENT-ADAPTERS.md): the models-vs-agents distinction, the environment-based governance model (worktree sandbox, hard timeout, `env` for secrets), the new-adapter recipe (5 steps with the canary requirement), and the state table for OpenCode / Codex / Claude Code / Copilot.

Quick path for a new CLI agent:

1. Create `melian/adapters/agents/<name>.py` implementing `IAgentProvider` — `run(task)` builds the headless command with `cwd=task.cwd`, `timeout_s=task.timeout_s`, args as a list (never shell).
2. Use the shared runner (`agents/runner.py`): process-tree kill, stdin closed, output captured to temp files.
3. Tests: copy the shell of `tests/adapters/test_opencode.py` — command shape, cwd/timeout/env travel, exit codes map to `ok`, malicious prompt travels as one argv.
4. **Canary against the real binary** before claiming SUPPORTED: a trivial task in a temp dir; without it the state is UNVERIFIED.
5. Document the evidence in `support_status()` and the table.
