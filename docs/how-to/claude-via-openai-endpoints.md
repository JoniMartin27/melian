# How-to: Claude Code via OpenAI-compatible endpoints

> 🌐 **English** · [Español](../es/how-to/claude-via-openai-endpoints.md)

Claude Code speaks only the Anthropic dialect (`/v1/messages`). The bundled `AnthropicShim` translates it — requests, responses, streaming SSE **and the full tool loop** — to any OpenAI-compatible `chat/completions` endpoint. No Anthropic credentials needed.

```python
from melian.adapters.agents.anthropic_shim import AnthropicShim
from melian.adapters.agents import ClaudeCodeProvider, AgentTask

shim = AnthropicShim(target="https://your-endpoint/v1",
                     api_key=os.environ["KEY"]).start()
try:
    agent = ClaudeCodeProvider(binary="claude")
    r = agent.run(AgentTask(
        prompt="…", model="your-model", cwd="worktrees/C-1",
        timeout_s=900,
        env={"ANTHROPIC_BASE_URL": shim.url,
             "ANTHROPIC_AUTH_TOKEN": "shim-no-login",
             "ANTHROPIC_CUSTOM_MODEL_OPTION": "your-model",
             "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}))
finally:
    shim.stop()
```

Real E2E canary evidence in the repo: Claude Code edited a file via the shim through a custom model endpoint (see the adapters table in the [README](../../README.md)).
