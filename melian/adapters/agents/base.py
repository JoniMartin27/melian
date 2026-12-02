"""IAgentProvider — adapters for AGENTS with hands.

.. note::
   Component of **Melian**. Second family of
   adapters, alongside :class:`IModelProvider`.

Key distinction
----------------
A **model** (:class:`IModelProvider`) is a brain without hands:
``complete(prompt) -> text``. An **agent** is a complete worker
(Claude Code, OpenCode, Codex, Copilot CLI): it thinks up a
plan, reads and edits files, runs commands, self-corrects.

Governance
----------
That is why the interface does NOT accept the agent's "effects"
in its API: the harness governs through the ENVIRONMENT:

- the task's ``cwd`` = the contract's worktree (the agent can
  only break ITS file sandbox);
- ``timeout_s`` always finite (never endless loops);
- ``env`` to inject credentials/config without them traveling in
  the prompt (not in logs nor on the bus);
- validation is on the EFFECT: postconditions executed
  against the worktree when the agent finishes (real diff/state,
  not what the agent "says" it did).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class AgentTask:
    """A task for an agent: what, where, with what, and for how long.

    Parameters
    ----------
    prompt
       The task in natural language (the contract spec reduces to
       this; the dome's context travels inside).
    model
       Model to use, in the agent's format (e.g.
       ``nan/glm5.3-flash``). None = the agent's default.
    cwd
       Working directory — the harness places the contract's
       worktree HERE. None = current directory.
    timeout_s
       Execution ceiling (ALWAYS finite; default 600s).
    session
       Session id to continue a previous conversation with the
       same agent (resumability).
    env
       Additional environment variables (credentials, config).
    """

    prompt: str
    model: Optional[str] = None
    cwd: Optional[str] = None
    timeout_s: float = 600.0
    session: Optional[str] = None
    env: Optional[dict] = None


@dataclass(frozen=True)
class AgentRunResult:
    """The result of one agent execution.

    ``ok`` is the exit status of the agent's process — NOT the
    validity of the work. Validity is decided by the contract's
    postconditions on the effect (files, diff, checks).
    """

    ok: bool
    output: str                 # agent's final output
    exit_code: int
    session: Optional[str] = None
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class AgentCapabilities:
    """What an agent can truly do."""

    can_edit_files: bool = True
    can_run_commands: bool = True
    can_continue_sessions: bool = False


class IAgentProvider(ABC):
    """Interface for CLI agent adapters.

    Implementations: OpenCodeProvider (opencode run headless).
    The subprocess runner is injectable in each implementation
    so tests and CI run without network or binaries.
    """

    name: str = "agent"

    @abstractmethod
    def run(self, task: AgentTask) -> AgentRunResult:
        """Executes the task and returns the result with evidence."""

    @abstractmethod
    def capabilities(self) -> AgentCapabilities:
        """Declares what this agent can do."""
