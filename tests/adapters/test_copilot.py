import pytest

from melian.adapters.agents.base import AgentTask
from melian.adapters.agents.copilot import CopilotProvider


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


class TestCopilot:
    def test_builds_p_with_allow_all_and_no_ask(self):
        fr = FakeRunner()
        p = CopilotProvider(runner=fr)
        p.run(AgentTask(prompt="t", model="gpt-6-astra"))
        argv = fr.calls[0]["argv"]
        assert argv[0] == "copilot"
        assert argv[argv.index("-p") + 1] == "t"
        assert "--allow-all-tools" in argv
        assert "--no-ask-user" in argv
        assert "-s" in argv
        assert argv[argv.index("--model") + 1] == "gpt-6-astra"

    def test_session_with_resume_equality(self):
        fr = FakeRunner()
        CopilotProvider(runner=fr).run(AgentTask(prompt="x", session="s9"))
        assert "--resume=s9" in fr.calls[0]["argv"]

    def test_cwd_timeout_viajan(self):
        fr = FakeRunner()
        CopilotProvider(runner=fr).run(
            AgentTask(prompt="x", cwd="/wt", timeout_s=60.0))
        c = fr.calls[0]
        assert c["cwd"] == "/wt" and c["timeout_s"] == 60.0

    def test_malicious_prompt_single_argv(self):
        fr = FakeRunner()
        CopilotProvider(runner=fr).run(AgentTask(prompt=MALICIOSO))
        assert fr.calls[0]["argv"].count(MALICIOSO) == 1

    def test_exit_maps_to_ok(self):
        p = CopilotProvider(runner=FakeRunner(stdout="x", exit_code=3))
        assert p.run(AgentTask(prompt="x")).ok is False
