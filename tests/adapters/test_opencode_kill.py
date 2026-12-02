"""Tests for process-tree kill.

Reproduced finding (, reviewer): after a timeout,
subprocess.run killed only the parent and the agent's children stayed
ALIVE (3 orphans). The runner now starts the agent in its own
process group and the timeout kills the WHOLE group.

These tests use REAL processes (python that spawns children) — no
network or external binaries, they run in CI.
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from melian.adapters.agents.opencode import _subprocess_runner

# the interpreter running the tests ("python3" does not exist on Windows)
PY = sys.executable


def _vivo(pid: int) -> bool:
    if os.name == "nt":
        # os.kill(pid, 0) on Windows is TerminateProcess(pid, 0): it would
        # KILL the process and make every "no orphans" assert pass vacuously
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL,
                                    wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE,
                                           ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE = 0x1000, 259
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _script_colgado(path: Path, pidfile: Path) -> Path:
    """Script that spawns a child and both hang (like an agent)."""
    path.write_text(
        "import subprocess, sys, time\n"
        "hijo = subprocess.Popen([sys.executable, '-c', "
        "'import time; time.sleep(300)'])\n"
        f"open(r'{pidfile}', 'w').write(str(hijo.pid))\n"
        "time.sleep(300)\n")
    return path


class TestTreeKill:
    def test_the_timeout_kills_the_parent_and_its_children(self, tmp_path: Path):
        """The whole tree dies: no orphans."""
        pidfile = tmp_path / "hijo.pid"
        script = _script_colgado(tmp_path / "colgado.py", pidfile)

        out, code = _subprocess_runner(
            [PY, str(script)], timeout_s=1.5)

        assert code == 124
        assert "TIMEOUT" in out
        # wait for the pidfile to exist (the child was created before the kill)
        for _ in range(50):
            if pidfile.exists():
                break
            time.sleep(0.1)
        assert pidfile.exists(), "el hijo nunca llego a crearse"
        pid_hijo = int(pidfile.read_text().strip())
        # give killpg a margin to take effect
        for _ in range(30):
            if not _vivo(pid_hijo):
                break
            time.sleep(0.1)
        assert not _vivo(pid_hijo), \
            "huerfano: el hijo del agente sobrevivio al timeout"

    def test_the_normal_process_ends_with_its_exit_code(self):
        out, code = _subprocess_runner(
            [PY, "-c", "print('hola'); raise SystemExit(3)"],
            timeout_s=10)
        assert code == 3
        assert "hola" in out

    def test_missing_binary_is_clear_127(self):
        out, code = _subprocess_runner(
            ["/no/existe/binario"], timeout_s=5)
        assert code == 127
        assert "not found" in out

    def test_stdout_and_stderr_are_collected(self):
        out, code = _subprocess_runner(
            [PY, "-c",
             "import sys; print('out'); print('err', file=sys.stderr)"],
            timeout_s=10)
        assert code == 0
        assert "out" in out and "err" in out


class TestSweepOnNormalExit:
    def test_agent_spawning_children_and_exiting_leaves_no_grandchildren(self, tmp_path: Path):
        """Reviewer's corner case (): the agent launches a
        background process and TERMINATES fine (exit 0). Without the
        sweep, that grandchild survives; with it, it dies with the group."""
        pidfile = tmp_path / "nieto.pid"
        script = tmp_path / "suelta.py"
        script.write_text(
            "import subprocess, sys\n"
            "hijo = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(300)'])\n"
            f"open(r'{pidfile}', 'w').write(str(hijo.pid))\n"
            "# el 'agente' sale limpio, dejando el hijo vivo\n")
        out, code = _subprocess_runner(
            [PY, str(script)], timeout_s=10)
        assert code == 0   # salio BIEN
        for _ in range(50):
            if pidfile.exists():
                break
            time.sleep(0.1)
        pid_nieto = int(pidfile.read_text().strip())
        for _ in range(30):
            if not _vivo(pid_nieto):
                break
            time.sleep(0.1)
        assert not _vivo(pid_nieto), \
            "nieto huerfano: sobrevivio a la salida limpia del agente"


class TestClosedStdin:
    def test_a_cli_that_reads_stdin_does_not_hang_the_runner(self, tmp_path):
        """Codex canary finding (): 'Reading
        additional input from stdin...' — with stdin inherited alive,
        the CLI waits for EOF forever and wait() never returns. With
        DEVNULL the EOF is immediate."""
        import time
        script = tmp_path / "lee_stdin.py"
        script.write_text(
            "import sys\n"
            "extra = sys.stdin.read()   # EOF inmediato con DEVNULL\n"
            "print('leido:', repr(extra))\n")
        t0 = time.time()
        out, code = _subprocess_runner(
            [PY, str(script)], timeout_s=10)
        assert code == 0
        assert time.time() - t0 < 5          # no se colgo
        assert "leido: ''" in out            # EOF: cadena vacia
