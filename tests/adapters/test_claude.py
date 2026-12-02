import pytest

from melian.adapters.agents.base import AgentTask
from melian.adapters.agents.claude import ClaudeCodeProvider


class FakeRunner:
    def __init__(self, stdout="hecho", exit_code=0):
        self.calls = []
        self._stdout = stdout
        self._exit = exit_code

    def __call__(self, argv, cwd=None, timeout_s=None, env=None):
        self.calls.append({"argv": argv, "cwd": cwd,
                           "timeout_s": timeout_s, "env": env})
        return self._stdout, self._exit


MALICIOSO = "x; rm -rf / && $(pwn) `id`"


class TestClaude:
    def test_builds_p_with_model_and_permissions(self):
        fr = FakeRunner()
        p = ClaudeCodeProvider(runner=fr)
        p.run(AgentTask(prompt="t", model="sonnet"))
        argv = fr.calls[0]["argv"]
        assert argv[:3] == ["claude", "-p", "t"]
        assert argv[argv.index("--model") + 1] == "sonnet"
        assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
        assert argv[argv.index("--allowedTools") + 1].startswith("Read,Write,Edit")
        # the prompt does NOT go after --allowedTools (variadic flag)
        assert argv.index("t") < argv.index("--allowedTools")

    def test_session_with_resume(self):
        fr = FakeRunner()
        ClaudeCodeProvider(runner=fr).run(
            AgentTask(prompt="x", session="abc"))
        argv = fr.calls[0]["argv"]
        assert argv[argv.index("--resume") + 1] == "abc"

    def test_cwd_is_the_process(self):
        fr = FakeRunner()
        ClaudeCodeProvider(runner=fr).run(AgentTask(prompt="x", cwd="/wt"))
        assert fr.calls[0]["cwd"] == "/wt"

    def test_malicious_prompt_single_argv(self):
        fr = FakeRunner()
        ClaudeCodeProvider(runner=fr).run(AgentTask(prompt=MALICIOSO))
        assert fr.calls[0]["argv"].count(MALICIOSO) == 1

    def test_exit_maps_to_ok(self):
        p = ClaudeCodeProvider(runner=FakeRunner(stdout="boom", exit_code=1))
        r = p.run(AgentTask(prompt="x"))
        assert r.ok is False
