> 🌐 [English](../../how-to/claude-via-openai-endpoints.md) · **Español** — la versión inglesa es la autoritativa

# How-to: Claude Code vía endpoints OpenAI-compatibles

Claude Code solo habla el dialecto de Anthropic (`/v1/messages`). El `AnthropicShim` incluido lo traduce — peticiones, respuestas, streaming SSE **y el bucle completo de herramientas** — a cualquier endpoint OpenAI-compatible `chat/completions`. No hacen falta credenciales de Anthropic.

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

Evidencia canary E2E real en el repo: Claude Code editó un fichero vía el shim a través de un endpoint de modelos propio (ver la tabla de adaptadores en el [README](../../../README.md)).
