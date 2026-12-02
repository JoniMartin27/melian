"""Subprocess runner for CLI agents.

Shared by all CLI IAgentProviders: finite timeout, capture to
files (never hangable pipes) and a full process-tree KILL —
on timeout or normal exit. See the findings history in the
docstrings; the tests in test_opencode_kill.py are the proof
of the invariants.

Platforms
---------
- **POSIX**: the agent runs in its own process group
  (``start_new_session``) and the tree is killed with ``killpg``.
- **Windows**: there are no process groups to signal (``os.killpg``
  does not exist). The agent is started SUSPENDED, assigned to a
  Job Object and only then resumed, so every descendant is born
  inside the job; ``TerminateJobObject`` kills the whole tree, also
  after the parent has already exited. Pure ``ctypes``, no deps.
"""
from __future__ import annotations

import os
import shutil
import subprocess


def subprocess_runner(argv: list, cwd=None, timeout_s=None,
                       env=None) -> tuple[str, int]:
    """Real runner: timeout + full process-tree KILL.

    Reproduced and closed findings:

    - **Orphans on timeout**: subprocess.run killed only the
      parent; the agent's children stayed alive (3 orphans).
      Fix: the agent runs in its OWN process group
      (start_new_session) and the timeout does a killpg SIGKILL.
      On Windows, the equivalent is a Job Object.
    - **Orphans on normal exit**: an agent that spawns background
      processes and exits leaves them alive. Fix: a killpg sweep
      (Windows: TerminateJobObject) also after normal exit.
    - **Hang during reaping**: if a grandchild inherits the stdout
      pipes, communicate() waits for its EOF even though the
      parent already exited (real test: exit 124 instead of 0).
      Fix: output is captured to temporary FILES, never to
      pipes — reaping never depends on the descendants.
    - **Hang from an open stdin** (, Codex canary):
      a CLI that reads additional stdin ("Reading additional input
      from stdin...") blocks forever if it inherits a live stdin.
      Fix: stdin=DEVNULL — immediate EOF.
    - **Windows shims** (``claude``, ``codex``, ``opencode`` are
      ``.cmd`` files installed by npm): CreateProcess does not apply
      PATHEXT, so ``Popen(["claude", ...])`` raised FileNotFoundError.
      Fix: argv[0] is resolved with ``shutil.which`` on Windows.
    """
    import tempfile
    full_env = None
    if env:
        full_env = dict(os.environ)
        full_env.update(env)

    if os.name == "nt":
        argv = _resolve_windows_binary(argv, full_env)

    with tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                errors="replace") as fout, \
         tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                errors="replace") as ferr:
        if os.name == "nt":
            return _run_windows(argv, cwd, timeout_s, full_env, fout, ferr)
        return _run_posix(argv, cwd, timeout_s, full_env, fout, ferr)


def _collect(fout, ferr) -> str:
    fout.seek(0); ferr.seek(0)
    out = fout.read()
    err = ferr.read()
    return out + (("\n" + err) if err else "")


def _run_posix(argv, cwd, timeout_s, full_env, fout, ferr):
    import signal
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
        fout.seek(0)
        return (f"TIMEOUT after {timeout_s}s (full tree "
                f"terminated)\n{fout.read()}"), 124
    # sweep also on NORMAL exit: background grandchildren
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return _collect(fout, ferr), proc.returncode


# ---------------------------------------------------------------
# Windows
# ---------------------------------------------------------------

def _resolve_windows_binary(argv: list, env=None) -> list:
    """``claude`` -> ``C:\\...\\claude.cmd`` (PATHEXT lookup).

    Only bare names are resolved; explicit paths are left untouched so
    a missing binary still yields the clear 127.
    """
    if not argv:
        return argv
    first = str(argv[0])
    if os.path.dirname(first):
        return argv
    path = (env or os.environ).get("PATH")
    found = shutil.which(first, path=path)
    if found:
        return [found, *argv[1:]]
    return argv


class _WindowsJob:
    """Minimal Job Object wrapper (kill-on-close + terminate)."""

    _CREATE_SUSPENDED = 0x00000004
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_SUSPEND_RESUME = 0x0800
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JobObjectExtendedLimitInformation = 9

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self._ct = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ntdll = ctypes.WinDLL("ntdll")
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.SetInformationJobObject.argtypes = (
            wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE,
                                                 wintypes.HANDLE)
        k32.TerminateJobObject.restype = wintypes.BOOL
        k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL,
                                    wintypes.DWORD)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
        ntdll.NtResumeProcess.restype = ctypes.c_long
        self._k32, self._ntdll = k32, ntdll

        class _Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class _Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in (
                "ReadOperationCount", "WriteOperationCount",
                "OtherOperationCount", "ReadTransferCount",
                "WriteTransferCount", "OtherTransferCount")]

        class _Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", _Basic),
                        ("IoInfo", _Io),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _Extended()
        info.BasicLimitInformation.LimitFlags = \
            self._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(
                self.handle, self._JobObjectExtendedLimitInformation,
                ctypes.byref(info), ctypes.sizeof(info)):
            err = ctypes.get_last_error()
            k32.CloseHandle(self.handle)
            raise ctypes.WinError(err)

    def adopt_and_resume(self, pid: int) -> None:
        """Assign the (suspended) process to the job, then resume it."""
        ct, k32 = self._ct, self._k32
        hproc = k32.OpenProcess(
            self._PROCESS_TERMINATE | self._PROCESS_SET_QUOTA
            | self._PROCESS_SUSPEND_RESUME, False, pid)
        if not hproc:
            raise ct.WinError(ct.get_last_error())
        try:
            if not k32.AssignProcessToJobObject(self.handle, hproc):
                err = ct.get_last_error()
                self._ntdll.NtResumeProcess(hproc)  # never leave it frozen
                raise ct.WinError(err)
            status = self._ntdll.NtResumeProcess(hproc)
            if status != 0:
                raise OSError(f"NtResumeProcess failed: 0x{status:08x}")
        finally:
            k32.CloseHandle(hproc)

    def terminate(self, code: int = 1) -> None:
        self._k32.TerminateJobObject(self.handle, code)

    def close(self) -> None:
        if self.handle:
            self._k32.CloseHandle(self.handle)  # kill-on-close
            self.handle = None


def _run_windows(argv, cwd, timeout_s, full_env, fout, ferr):
    try:
        job = _WindowsJob()
    except OSError:
        job = None
    flags = subprocess.CREATE_NEW_PROCESS_GROUP
    if job is not None:
        flags |= _WindowsJob._CREATE_SUSPENDED
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=full_env,
            stdin=subprocess.DEVNULL,
            stdout=fout, stderr=ferr,
            creationflags=flags)
    except FileNotFoundError as e:
        if job is not None:
            job.close()
        return f"binary not found: {e}", 127

    if job is not None:
        try:
            job.adopt_and_resume(proc.pid)
        except OSError:
            # could not adopt (e.g. nested-job restrictions): the process
            # has been resumed; fall back to taskkill /T for the tree
            job.close()
            job = None

    def kill_tree(code: int) -> None:
        if job is not None:
            job.terminate(code)
        else:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True)

    try:
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            kill_tree(124)
            proc.wait()
            fout.seek(0)
            return (f"TIMEOUT after {timeout_s}s (full tree "
                    f"terminated)\n{fout.read()}"), 124
        # sweep on NORMAL exit: background grandchildren die with the job
        # (without a job, the parent is gone and taskkill /T cannot find
        # its orphans — best effort only)
        if job is not None:
            job.terminate(0)
        return _collect(fout, ferr), proc.returncode
    finally:
        if job is not None:
            job.close()
