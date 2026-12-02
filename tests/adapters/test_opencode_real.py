import shutil
"""E2E failure tests with the REAL OpenCode binary.

They run ONLY if the binary and the config with a key exist (like
the canary): in CI without opencode they skip themselves. Locally
they verify the failure paths with real processes:

- nonexistent model -> real exit != 0 -> ok=False
- timeout with real work -> the whole tree dies (no orphans)

The config is looked up in OC_CANARY_DIR (dir with opencode.json).
See scripts/canary_hermes.py for the config deploy pattern.
"""
import os
import subprocess
import time
from pathlib import Path

import pytest

from melian.adapters.agents.base import AgentTask
from melian.adapters.agents.opencode import OpenCodeProvider, _subprocess_runner

BIN = os.environ.get("MELIAN_OPENCODE_BIN", "opencode")
CANARY_DIR = os.environ.get("OC_CANARY_DIR", "/tmp/oc-fail")
TIENE_BIN = shutil.which(BIN) is not None

pytestmark = pytest.mark.skipif(
    not TIENE_BIN,
    reason="no opencode binary and no canary config (see OC_CANARY_DIR)")


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


class TestFailuresReales:
    def test_nonexistent_model_is_a_real_failure(self):
        """Exit != 0 from the real binary: ok=False, not an exception."""
        p = OpenCodeProvider(binary=BIN, default_model="nan/modelo-inexistente")
        r = p.run(AgentTask(prompt="di OK", cwd=CANARY_DIR, timeout_s=60))
        assert r.exit_code != 0
        assert r.ok is False
        assert "Model unavailable" in r.output or "Error" in r.output

    def test_timeout_with_real_work_leaves_no_orphans(self):
        """The finding's case: a real agent working, a short
        timeout, TREE kill — neither the binary nor its children survive."""
        p = OpenCodeProvider(binary=BIN, default_model="nan/glm5.3-flash")
        r = p.run(AgentTask(
            prompt="escribe un ensayo muy largo sobre la historia de unix",
            cwd=CANARY_DIR, timeout_s=4.0))
        assert r.exit_code == 124
        assert r.ok is False
        assert "TIMEOUT" in r.output
        # margin and orphan verification: no opencode left alive
        time.sleep(2)
        res = subprocess.run(["pgrep", "-x", "opencode"],
                             capture_output=True, text=True)
        assert res.stdout.strip() == "", \
            f"huerfanos: {res.stdout.strip()}"

    def test_runner_reaps_the_dead_process(self):
        """After killpg no zombies remain: the final communicate
        reaps the process."""
        p = OpenCodeProvider(binary=BIN, default_model="nan/glm5.3-flash")
        r = p.run(AgentTask(prompt="x", cwd=CANARY_DIR, timeout_s=2.0))
        assert r.exit_code == 124
        # if there were a zombie, defunct would appear among system processes
        res = subprocess.run(
            ["ps", "-eo", "stat,comm"], capture_output=True, text=True)
        zombies = [l for l in res.stdout.splitlines()
                   if l.startswith("Z") and "opencode" in l]
        assert zombies == []
