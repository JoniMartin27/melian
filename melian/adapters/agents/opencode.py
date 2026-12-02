"""OpenCodeProvider — OpenCode as a governed agent.

.. note::
   Component of **Melian**. First real
   :class:`IAgentProvider` adapter: `opencode run` in headless mode.

Verified with a real canary (2026-12-01): OpenCode v2.4.3 talking
to the registry's OpenAI-compatible models endpoint
(``nan/glm5.3-flash`` responds). The model provider config
(``opencode.json`` with ``@ai-sdk/openai-compatible``) is placed
by the DEPLOY (task directory), not by this adapter: the key
never travels in the code nor on the bus.

Harness governance over the agent:
- task's ``cwd`` = the contract's worktree (file sandbox)
- ``timeout_s`` always finite (kill on the subprocess)
- the task's ``env`` is passed to the process (clean credentials)
- the validity of the work is decided by postconditions on the
  worktree, not the exit code
"""
from __future__ import annotations

import subprocess
from typing import Callable, Optional

from .base import (
    AgentCapabilities,
    AgentRunResult,
    AgentTask,
    IAgentProvider,
)

#: signature of the injectable runner: (argv, cwd, timeout_s, env) -> (stdout, exit)
Runner = Callable[[list, Optional[str], Optional[float], Optional[dict]],
                  tuple[str, int]]


#: compatibility alias: the runner now lives in .runner
from .runner import subprocess_runner as _subprocess_runner  # noqa: F401



class OpenCodeProvider(IAgentProvider):
    """OpenCode (opencode.ai) in headless mode.

    Parameters
    ----------
    runner
       Injectable subprocess runner (tests/CI without the binary).
    binary
       Binary path/alias (default ``opencode``).
    default_model
       Default model in ``provider/model`` format.
    """

    name = "opencode"

    def __init__(self, runner: Optional[Runner] = None,
                 binary: str = "opencode",
                 default_model: Optional[str] = None):
        self._runner = runner or _subprocess_runner
        self._binary = binary
        self._default_model = default_model

    def run(self, task: AgentTask) -> AgentRunResult:
        argv = [self._binary, "run"]
        model = task.model or self._default_model
        if model:
            argv += ["--model", model]
        if task.session:
            argv += ["--session", task.session]
        argv.append(task.prompt)

        stdout, exit_code = self._runner(
            argv, cwd=task.cwd, timeout_s=task.timeout_s, env=task.env)

        # bounded output: a verbose agent can't bloat the bus
        # (explicit cap, never silently truncated beyond the log)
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
