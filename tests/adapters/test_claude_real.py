"""E2E tests with the REAL Claude Code binary via anthropic-shim.

They run ONLY if the Claude Code binary, the shim and the key exist
(canary pattern): in CI without any of these they skip themselves.

Scenario: ClaudeCodeProvider -> claude -p -> AnthropicShim ->
an OpenAI-compatible endpoint. The agent edits
a real file in the task directory.
"""
import os
import re
import shutil
from pathlib import Path

import pytest

from melian.adapters.agents.base import AgentTask
from melian.adapters.agents.claude import ClaudeCodeProvider
from melian.adapters.agents.anthropic_shim import AnthropicShim

BIN = os.environ.get("MELIAN_CLAUDE_BIN", "claude")


def _api_key() -> str:
    return os.environ.get("OPENAI_API_KEY", "")


TIENE_BIN = shutil.which(BIN) is not None and bool(_api_key())

pytestmark = pytest.mark.skipif(
    not TIENE_BIN,
    reason="no claude binary and no OPENAI_API_KEY")


@pytest.fixture(scope="module")
def shim():
    s = AnthropicShim(target="https://api.your-endpoint.example/v1",
                      api_key=_api_key()).start()
    yield s
    s.stop()


class TestRealCanary:
    def test_agent_edits_a_file_via_shim(self, shim, tmp_path):
        p = ClaudeCodeProvider(binary=BIN)
        r = p.run(AgentTask(
            prompt=("Crea un fichero llamado canary.txt con el "
                    "contenido exacto: ok-shim"),
            model="glm5.3-flash",
            cwd=str(tmp_path),
            timeout_s=420.0,
            env={"ANTHROPIC_BASE_URL": shim.url,
                 "ANTHROPIC_AUTH_TOKEN": "shim-no-login",
                 "ANTHROPIC_CUSTOM_MODEL_OPTION": "glm5.3-flash",
                 "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}))
        assert r.ok is True
        assert r.exit_code == 0
        assert (tmp_path / "canary.txt").read_text().strip() == "ok-shim"
