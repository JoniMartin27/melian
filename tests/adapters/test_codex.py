import pytest

from melian.adapters.agents.base import AgentTask
from melian.adapters.agents.codex import CodexProvider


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


class TestCodex:
    def test_builds_exec_with_model_and_workspace(self):
        fr = FakeRunner()
        p = CodexProvider(runner=fr)
        p.run(AgentTask(prompt="t", model="gpt-6.2-sol", cwd="/wt/1"))
        argv = fr.calls[0]["argv"]
        assert argv[:2] == ["codex", "exec"]
        assert argv[argv.index("--model") + 1] == "gpt-6.2-sol"
        assert argv[argv.index("--cd") + 1] == "/wt/1"
        assert argv[argv.index("--sandbox") + 1] == "workspace-write"
        assert "t" in argv

    def test_sandbox_configurable_and_validated(self):
        fr = FakeRunner()
        p = CodexProvider(runner=fr, sandbox="read-only")
        p.run(AgentTask(prompt="x"))
        assert fr.calls[0]["argv"][fr.calls[0]["argv"].index("--sandbox") + 1] == "read-only"
        with pytest.raises(ValueError):
            CodexProvider(sandbox="magia")

    def test_read_only_cannot_edit(self):
        p = CodexProvider(runner=FakeRunner(), sandbox="read-only")
        assert p.capabilities().can_edit_files is False
        p2 = CodexProvider(runner=FakeRunner())
        assert p2.capabilities().can_edit_files is True

    def test_cwd_timeout_env_viajan(self):
        fr = FakeRunner()
        p = CodexProvider(runner=fr)
        p.run(AgentTask(prompt="x", cwd="/wt", timeout_s=33.0,
                        env={"K": "V"}))
        c = fr.calls[0]
        assert c["cwd"] == "/wt" and c["timeout_s"] == 33.0
        assert c["env"]["K"] == "V"

    def test_malicious_prompt_single_argv(self):
        fr = FakeRunner()
        CodexProvider(runner=fr).run(AgentTask(prompt=MALICIOSO))
        assert fr.calls[0]["argv"].count(MALICIOSO) == 1

    def test_exit_maps_to_ok(self):
        p = CodexProvider(runner=FakeRunner(stdout="err", exit_code=2))
        r = p.run(AgentTask(prompt="x"))
        assert r.ok is False and r.exit_code == 2
