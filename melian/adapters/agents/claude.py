"""ClaudeCodeProvider — Claude Code CLI as a governed agent.

.. note::
   Component of **Melian**. :class:`IAgentProvider` adapter
   for ``claude -p`` (print/headless mode: runs once and exits).

Governance mapping
------------------
- task's ``cwd`` → process cwd (Claude works in the
  directory it starts from = the contract's worktree)
- ``--permission-mode acceptEdits`` by default: accepts file
  edits (its job) without opening interactive prompts; dangerous
  permissions still require the CLI's approval
- finite timeout → process-tree kill (shared runner)
- model via ``--model`` (alias or full name)
- session: ``--resume <id>`` to continue a previous conversation

Support status: see :meth:`support_status` — without a real
canary passed (requires Anthropic credentials), UNVERIFIED.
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


class ClaudeCodeProvider(IAgentProvider):
    """Claude Code (``claude -p``) in headless mode.

    Parameters
    ----------
    runner
       Injectable subprocess runner (tests/CI without the binary).
    binary
       Binary path/alias (default ``claude``).
    default_model
       Default model (e.g. ``sonnet``).
    permission_mode
       CLI permission mode (default ``acceptEdits``).
    """

    name = "claude-code"

    def __init__(self, runner=None, binary: str = "claude",
                 default_model: Optional[str] = None,
                 permission_mode: str = "acceptEdits",
                 allowed_tools: str =
                 "Read,Write,Edit,Bash,Glob,Grep,NotebookEdit"):
        self._runner = runner or subprocess_runner
        self._binary = binary
        self._default_model = default_model
        self._permission_mode = permission_mode
        self._allowed_tools = allowed_tools

    def run(self, task: AgentTask) -> AgentRunResult:
        # mind the order: --allowedTools is variadic and would swallow a
        # later positional prompt as another tool (finding from the
        # real canary,). The prompt stays glued to -p.
        argv = [self._binary, "-p", task.prompt]
        model = task.model or self._default_model
        if model:
            argv += ["--model", model]
        if task.session:
            argv += ["--resume", task.session]
        argv += ["--permission-mode", self._permission_mode]
        # headless: the work tools are explicitly allowlisted
        # — without this, Write comes out BLOCKED; the harness's
        # sandbox remains the cwd/worktree
        argv += ["--allowedTools", self._allowed_tools]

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
                 "cwd": task.cwd},
        )

    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            can_edit_files=True,
            can_run_commands=True,
            can_continue_sessions=True,
        )
