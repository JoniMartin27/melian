"""Tests for OpenCodeProvider.

OpenCode (opencode.ai) as the first real agent: `opencode run` in
headless mode. The subprocess runner is injectable — the tests run
without network or CLI; the real canary uses the real one (already
verified against nan/glm5.3-flash).
"""
import pytest

from melian.adapters.agents.base import AgentRunResult, AgentTask
from melian.adapters.agents.opencode import OpenCodeProvider


class FakeRunner:
    """Fake runner: captures argv/cwd and returns the agreed output."""

    def __init__(self, stdout="hecho", exit_code=0):
        self.calls = []
        self._stdout = stdout
        self._exit = exit_code

    def __call__(self, argv, cwd=None, timeout_s=None, env=None):
        self.calls.append({"argv": argv, "cwd": cwd,
                           "timeout_s": timeout_s, "env": env})
        return self._stdout, self._exit


class TestCommand:
    def test_builds_run_with_prompt_and_model(self):
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        p.run(AgentTask(prompt="arregla el test", model="nan/glm5.3-flash"))
        argv = fr.calls[0]["argv"]
        assert argv[0] == "opencode"
        assert "run" in argv
        assert "--model" in argv
        assert argv[argv.index("--model") + 1] == "nan/glm5.3-flash"
        assert "arregla el test" in argv

    def test_task_cwd_is_the_process_cwd(self):
        """The contract's worktree: the agent works THERE."""
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        p.run(AgentTask(prompt="x", cwd="/tmp/worktree-1"))
        assert fr.calls[0]["cwd"] == "/tmp/worktree-1"

    def test_finite_timeout_is_passed_to_the_runner(self):
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        p.run(AgentTask(prompt="x", timeout_s=42.0))
        assert fr.calls[0]["timeout_s"] == 42.0

    def test_session_to_continue(self):
        """--session s1: the agent resumes previous context."""
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        p.run(AgentTask(prompt="y ahora esto", session="s1"))
        argv = fr.calls[0]["argv"]
        assert "--session" in argv
        assert argv[argv.index("--session") + 1] == "s1"

    def test_configurable_binary(self):
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr, binary="/ruta/opencode")
        p.run(AgentTask(prompt="x"))
        assert fr.calls[0]["argv"][0] == "/ruta/opencode"


class TestResult:
    def test_exit_zero_is_ok(self):
        p = OpenCodeProvider(runner=FakeRunner(stdout="listo", exit_code=0))
        r = p.run(AgentTask(prompt="x"))
        assert r.ok is True
        assert r.output == "listo"

    def test_nonzero_exit_is_not_ok(self):
        p = OpenCodeProvider(runner=FakeRunner(stdout="error X", exit_code=1))
        r = p.run(AgentTask(prompt="x"))
        assert r.ok is False
        assert r.exit_code == 1
        assert "error X" in r.output

    def test_the_prompt_travels_in_the_command_message(self):
        """Without --prompt-file: the message is the positional args."""
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        p.run(AgentTask(prompt="corre los tests"))
        argv = fr.calls[0]["argv"]
        assert "corre los tests" in argv


class TestGovernance:
    def test_task_env_is_passed(self):
        """The executor can inject environment (keys, config) without
        it traveling in the prompt or argv."""
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        p.run(AgentTask(prompt="x", env={"MI_VAR": "1"}))
        assert fr.calls[0]["env"]["MI_VAR"] == "1"

    def test_capabilities_declares_what_it_can(self):
        p = OpenCodeProvider(runner=FakeRunner())
        caps = p.capabilities()
        assert caps.can_edit_files is True
        assert caps.can_run_commands is True

    def test_registrable_name(self):
        assert OpenCodeProvider.name == "opencode"


class TestSeguridad:
    def test_prompt_with_shell_metacharacters_travels_as_a_single_argv(self):
        """Reviewer's R1 (): no shell injection. The
        prompt travels as ONE argv element (subprocess without
        shell), metacharacters are inert text."""
        fr = FakeRunner()
        p = OpenCodeProvider(runner=fr)
        malicioso = "x; rm -rf / && $(pwn) `id`"
        p.run(AgentTask(prompt=malicioso))
        argv = fr.calls[0]["argv"]
        # the whole prompt is ONE element of the list
        assert malicioso in argv
        assert argv.count(malicioso) == 1
        # and it is NOT split into several args by metacharacters
        assert len(argv) == argv.count(malicioso) + sum(
            1 for a in argv if a != malicioso)
        for a in argv:
            assert a != "rm"

    def test_the_real_runner_does_not_use_shell(self):
        """The real runner is subprocess with a list, never shell — and
        it starts the agent in its own group for the tree kill
       ."""
        import inspect
        from melian.adapters.agents import runner as runner_mod
        # whole module: the runner dispatches to per-platform helpers
        fuente = inspect.getsource(runner_mod)
        assert "shell=True" not in fuente
        assert "subprocess.Popen(" in fuente
        assert "start_new_session=True" in fuente          # POSIX
        assert "killpg" in fuente                          # POSIX
        assert "TerminateJobObject" in fuente              # Windows

    def test_enormous_output_does_not_break_the_result(self):
        """The agent's output can be huge: it is capped so the
        bus/storage does not blow up (explicit cap)."""
        fr = FakeRunner(stdout="x" * 1_000_000, exit_code=0)
        p = OpenCodeProvider(runner=fr)
        r = p.run(AgentTask(prompt="x"))
        assert len(r.output) <= 200_000  # acotado
        assert r.ok is True
