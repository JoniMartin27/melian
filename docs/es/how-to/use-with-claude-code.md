# How-to: Melian y Claude Code

> 🌐 [English](../../how-to/use-with-claude-code.md) · **Español** — la versión inglesa es la autoritativa

Hay **dos direcciones** de integración, y sirven para necesidades distintas:

1. **Melian gobierna a Claude Code** — Claude Code es un *worker* dentro del
   arnés: Melian crea el contrato, el presupuesto, el worktree, y delega la
   tarea a `claude -p`.
2. **Claude Code usa Melian** — Claude Code es tu agente diario y quieres
   que sus comandos riesgosos dejen rastro auditable: envuélvelos con el CLI
   `melian-govern`, o instala el subagente de Melian.

---

## 1. Melian gobierna a Claude Code (Claude Code como worker)

**¿Ya tienes Claude Code logueado con tu cuenta de Anthropic?** Entonces es
solo esto — sin shim, sin variables de entorno:

```python
from melian.adapters.agents import ClaudeCodeProvider
from melian.adapters.agents.base import AgentTask

agent = ClaudeCodeProvider()          # usa tu login existente de claude
result = agent.run(AgentTask(
    prompt="Añade docstrings a melian/core/bestof.py",
    cwd="worktrees/C-0001",           # el worktree del contrato = su sandbox
    timeout_s=900.0,
))
print(result.ok, result.output[:200])
```

Lo que Melian añade alrededor: la tarea corre en el worktree del contrato
(`cwd`), con timeout finito, kill del árbol de procesos completo al timeout
(sin huérfanos, sin cuelgues de stdin), y eventos
`agent.started/completed/failed` en el bus de auditoría.

Tu login de Claude Code y la selección de modelo funcionan como siempre. Usa
`ClaudeCodeProvider(default_model="sonnet")` para fijar modelo, y consulta la
[guía de adaptadores](../../AGENT-ADAPTERS.md) para `permission_mode` y
`allowed_tools`.

**¿Sin credenciales de Anthropic?** Si quieres que Claude Code corra contra
un endpoint OpenAI-compatible, para eso está el
[AnthropicShim](claude-via-openai-endpoints.md) — una ruta aparte, no un
requisito.

## 2. Claude Code usa Melian (Melian como guardián)

Trabajas *dentro* de Claude Code a diario y quieres gobernanza sin cambiar
tu flujo. Dos opciones, de la más ligera a la más fuerte.

### 2a. El CLI `melian-govern` (cero preparación)

Envuelve cualquier comando riesgoso; sus eventos caen en un bus persistente
y auditable:

```bash
pip install melian                      # o: pip install -e . desde un clon

melian-govern --contract C-DEPLOY-1 --action "deploy" \
    --bus .melian/bus.jsonl -- ./deploy.sh
```

```jsonl
{"type": "action.started", "contract_id": "C-DEPLOY-1", "agent_id": "you", ...}
{"type": "action.completed", "contract_id": "C-DEPLOY-1", "action": "deploy", ...}
```

Dile a Claude Code que lo use añadiendo una línea al `CLAUDE.md`/`AGENTS.md`
de tu proyecto:

```markdown
## Comandos gobernados
Envuelve todo deploy, push, migración o borrado con melian-govern:
  melian-govern --contract <ID> --action "<nombre>" --bus .melian/bus.jsonl -- <comando>
```

### 2b. El subagente de Melian (recomendado)

Copia [`examples/claude-code/melian-govern.md`](../../../examples/claude-code/melian-govern.md)
a tu proyecto como `.claude/agents/melian-govern.md`. Claude Code podrá
delegar cualquier operación riesgosa a un subagente especializado que conoce
las reglas de gobernanza — IDs de contrato, qué debe envolverse siempre, y
cómo reportar desde el bus:

```
> usa el subagente melian-govern para ejecutar la migración de base de datos
```

El subagente envuelve el comando, registra los eventos y devuelve el rastro
de auditoría. Tú sigues trabajando en Claude Code; todo lo gobernado cae en
el bus.

---

## ¿Qué dirección necesito?

| Quieres... | Usa |
|---|---|
| Agentes ejecutando contratos largos con presupuestos y postcondiciones | Dirección 1 (Melian gobierna) |
| Que tu Claude Code diario deje rastro auditable en operaciones riesgosas | Dirección 2 |
| Ambas | Componen: un sprint nocturno puede delegar a un Claude Code que a su vez envuelve comandos con `melian-govern` |
