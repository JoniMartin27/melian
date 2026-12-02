"""CopilotProvider — GitHub Copilot CLI as a governed agent.

.. note::
   Component of **Melian**. :class:`IAgentProvider` adapter
   for ``copilot -p`` (programmatic mode: runs the prompt and exits).

Governance mapping
------------------
- task's ``cwd`` → process cwd (the contract's worktree)
- ``--allow-all-tools`` is the headless way to grant work
  permissions — the harness's REAL sandbox is still the worktree:
  the agent can break ITS copy, not the repo
- ``--no-ask-user``: never pauses to ask (unattended night)
- finite timeout → process-tree kill (shared runner)
- model via ``--model``; session via ``--resume``
- ``-s`` suppresses decoration: clean output for the bus

Support status: see :meth:`support_status` — without a real
canary passed (requires GitHub Copilot authentication), UNVERIFIED.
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


class CopilotProvider(IAgentProvider):
    """GitHub Copilot CLI (``copilot -p``) in programmatic mode.

    Parameters
    ----------
    runner
       Injectable subprocess runner (tests/CI without the binary).
    binary
       Binary path/alias (default ``copilot``).
    default_model
       Default model (e.g. ``gpt-6-astra``).
    """

    name = "copilot"

    def __init__(self, runner=None, binary: str = "copilot",
                 default_model: Optional[str] = None):
        self._runner = runner or subprocess_runner
        self._binary = binary
        self._default_model = default_model

    def run(self, task: AgentTask) -> AgentRunResult:
        argv = [self._binary]
        model = task.model or self._default_model
        if model:
            argv += ["--model", model]
        if task.session:
            argv += [f"--resume={task.session}"]
        argv += ["-p", task.prompt,
                 "--allow-all-tools", "--no-ask-user", "-s"]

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
