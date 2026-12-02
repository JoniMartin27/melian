> 🌐 [English](../../how-to/add-an-agent-adapter.md) · **Español** — la versión inglesa es la autoritativa

# How-to: añadir un adaptador de agentes

La guía completa vive en [AGENT-ADAPTERS.md](../../AGENT-ADAPTERS.md): la distinción modelos-vs-agentes, el modelo de gobernanza basado en el entorno (sandbox de worktree, timeout duro, `env` para los secretos), la receta para nuevos adaptadores (5 pasos con el requisito del canary) y la tabla de estados de OpenCode / Codex / Claude Code / Copilot.

Ruta rápida para un nuevo agente CLI:

1. Crea `melian/adapters/agents/<name>.py` implementando `IAgentProvider` — `run(task)` construye la orden headless con `cwd=task.cwd`, `timeout_s=task.timeout_s`, argumentos como lista (nunca shell).
2. Usa el runner compartido (`agents/runner.py`): kill del árbol de procesos, stdin cerrado, salida capturada a ficheros temporales.
3. Tests: copia el esqueleto de `tests/adapters/test_opencode.py` — forma de la orden, cwd/timeout/env viajan, los códigos de salida se mapean a `ok`, el prompt malicioso viaja como un solo argv.
4. **Canary contra el binario real** antes de declarar SUPPORTED: una tarea trivial en un directorio temporal; sin él, el estado es UNVERIFIED.
5. Documenta la evidencia en `support_status()` y en la tabla.
