"""Tests for IAgentProvider — the second family of adapters.

An IModelProvider is a brain (text->text). An IAgentProvider
is a worker: it receives a TASK in a directory and returns a
result with evidence (output, exit code). The harness governs:
it decides cwd (the contract's worktree), model, timeout; it
validates postconditions over the EFFECT (the files that changed).
"""
import pytest

from melian.adapters.agents.base import (
    AgentCapabilities,
    AgentRunResult,
    AgentTask,
    IAgentProvider,
)


class EchoAgent(IAgentProvider):
    """Test agent: returns the prompt as-is."""

    name = "echo"

    def run(self, task: AgentTask) -> AgentRunResult:
        return AgentRunResult(ok=True, output=task.prompt, exit_code=0)

    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(can_edit_files=False,
                                 can_run_commands=False)


class TestTheInterface:
    def test_an_agent_run_returns_a_result(self):
        r = EchoAgent().run(AgentTask(prompt="haz X"))
        assert isinstance(r, AgentRunResult)
        assert r.ok is True
        assert r.output == "haz X"
        assert r.exit_code == 0

    def test_the_task_declares_the_environment(self):
        t = AgentTask(prompt="p", model="nan/glm5.3-flash",
                      cwd="/tmp/wt", timeout_s=120.0, session="s1")
        assert t.model == "nan/glm5.3-flash"
        assert t.cwd == "/tmp/wt"
        assert t.timeout_s == 120.0
        assert t.session == "s1"

    def test_sensible_default_values(self):
        t = AgentTask(prompt="p")
        assert t.cwd is None       # the executor sets the worktree
        assert t.timeout_s > 0     # there is ALWAYS a finite timeout
        assert t.model is None     # the agent default

    def test_agent_capabilities(self):
        caps = EchoAgent().capabilities()
        assert isinstance(caps, AgentCapabilities)
        assert caps.can_edit_files in (True, False)
        assert caps.can_run_commands in (True, False)

    def test_agent_that_fails(self):
        class FailAgent(IAgentProvider):
            name = "fail"
            def run(self, task):
                return AgentRunResult(ok=False, output="boom",
                                      exit_code=1)

            def capabilities(self):
                return AgentCapabilities()
        r = FailAgent().run(AgentTask(prompt="x"))
        assert r.ok is False
        assert r.exit_code == 1
