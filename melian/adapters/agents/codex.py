"""CodexProvider — OpenAI Codex CLI as a governed agent.

.. note::
   Component of **Melian**. :class:`IAgentProvider` adapter
   for `codex exec` (non-interactive mode, approvals=never by
   default in headless).

Governance mapping
------------------
- task's ``cwd`` → ``-C <dir>`` (the agent's workspace root)
- explicit sandbox ``-s workspace-write``: the agent can edit
  ITS worktree but not escape it (matches the harness sandbox:
  the subcontract's worktree)
- finite timeout → process-tree kill (shared runner)
- model via ``-m`` (configuration, not code)

Support status: see :meth:`support_status` — without a real
canary passed, UNVERIFIED.
"""
from __future__ import annotations

from typing import Optional

from .base import (
    AgentCapabilities,
    AgentRunResult,
    AgentTask,
    IAgentProvider,
)
from .runner import subprocess_runner


class CodexProvider(IAgentProvider):
    """OpenAI Codex CLI (``codex exec``) in headless mode.

    Parameters
    ----------
    runner
       Injectable subprocess runner (tests/CI without the binary).
    binary
       Binary path/alias (default ``codex``).
    default_model
       Default model (e.g. ``gpt-6.2-sol``).
    sandbox
       Codex sandbox policy: ``workspace-write`` (default,
       aligned with the contract's worktree) or ``read-only``.
    """

    name = "codex"

    def __init__(self, runner=None, binary: str = "codex",
                 default_model: Optional[str] = None,
                 sandbox: str = "workspace-write"):
        if sandbox not in ("read-only", "workspace-write",
                           "danger-full-access"):
            raise ValueError(f"invalid sandbox: {sandbox}")
        self._runner = runner or subprocess_runner
        self._binary = binary
        self._default_model = default_model
        self._sandbox = sandbox

    def run(self, task: AgentTask) -> AgentRunResult:
        argv = [self._binary, "exec"]
        model = task.model or self._default_model
        if model:
            argv += ["--model", model]
        if task.cwd:
            argv += ["--cd", task.cwd]
        argv += ["--sandbox", self._sandbox,
                 "--skip-git-repo-check"]   # harness's non-git worktrees
        argv.append(task.prompt)

        stdout, exit_code = self._runner(
            argv, cwd=task.cwd, timeout_s=task.timeout_s, env=task.env)

        if len(stdout) > 200_000:
            aviso = "\n...[output truncated: agent output cap]"
            stdout = stdout[:200_000 - len(aviso)] + aviso

        return AgentRunResult(
            ok=(exit_code == 0),
            output=stdout,
            exit_code=exit_code,
            raw={"binary": self._binary, "model": model,
                 "cwd": task.cwd, "sandbox": self._sandbox},
        )

    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            can_edit_files=(self._sandbox != "read-only"),
            can_run_commands=True,
            can_continue_sessions=True,
        )
