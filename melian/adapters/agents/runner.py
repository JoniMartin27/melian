"""Subprocess runner for CLI agents.

Shared by all CLI IAgentProviders: finite timeout, capture to
files (never hangable pipes) and a full process-tree KILL —
on timeout or normal exit. See the findings history in the
docstrings; the tests in test_opencode_kill.py are the proof
of the invariants.
"""
from __future__ import annotations

import subprocess

def subprocess_runner(argv: list, cwd=None, timeout_s=None,
                       env=None) -> tuple[str, int]:
    """Real runner: timeout + full process-tree KILL.

    Reproduced and closed findings:

    - **Orphans on timeout**: subprocess.run killed only the
      parent; the agent's children stayed alive (3 orphans).
      Fix: the agent runs in its OWN process group
      (start_new_session) and the timeout does a killpg SIGKILL.
    - **Orphans on normal exit**: an agent that spawns background
      processes and exits leaves them alive. Fix: a killpg sweep
      also after normal exit.
    - **Hang during reaping**: if a grandchild inherits the stdout
      pipes, communicate() waits for its EOF even though the
      parent already exited (real test: exit 124 instead of 0).
      Fix: output is captured to temporary FILES, never to
      pipes — reaping never depends on the descendants.
    - **Hang from an open stdin** (, Codex canary):
      a CLI that reads additional stdin ("Reading additional input
      from stdin...") blocks forever if it inherits a live stdin.
      Fix: stdin=DEVNULL — immediate EOF.
    """
    import os
    import signal
    import tempfile
    full_env = None
    if env:
        full_env = dict(os.environ)
        full_env.update(env)

    with tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                errors="replace") as fout, \
         tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                errors="replace") as ferr:
        try:
            proc = subprocess.Popen(
                argv, cwd=cwd, env=full_env,
                stdin=subprocess.DEVNULL,   # stdin CLOSED: a CLI that
                                            # reads stdin just reads
                                            # EOF, doesn't hang wait()
                stdout=fout, stderr=ferr,
                start_new_session=True)  # own group for killpg
        except FileNotFoundError as e:
            return f"binary not found: {e}", 127
        # pgid BEFORE waiting: after wait() the pid is reaped and
        # getpgid would fail (the sweep would be silently skipped)
        pgid = proc.pid   # start_new_session: leader of its own group
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            # kill the TREE: the whole group, not just the parent
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait()
            fout.seek(0); ferr.seek(0)
            return (f"TIMEOUT after {timeout_s}s (full tree "
                    f"terminated)\n{fout.read()}"), 124
        # sweep also on NORMAL exit: background grandchildren
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        fout.seek(0); ferr.seek(0)
        out = fout.read()
        err = ferr.read()
        return out + (("\n" + err) if err else ""), proc.returncode
