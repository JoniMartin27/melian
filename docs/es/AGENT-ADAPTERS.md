# La familia de agentes — `IAgentProvider`

> 🌐 [English](../AGENT-ADAPTERS.md) · **Español** — la versión inglesa es la autoritativa

> Estado: **Alpha** · documentación del harness Melian

## Por qué dos familias de adaptadores

El harness distingue dos clases de trabajadores, y no se gestionan igual:

| | `IModelProvider` | `IAgentProvider` |
|---|---|---|
| **Qué es** | Un cerebro sin manos | Un trabajador completo |
| **Qué hace** | `complete(prompt) -> text` | `run(task) -> effect` |
| **Lee/escribe ficheros** | No | Sí |
| **Ejecuta órdenes** | No | Sí |
| **Ejemplos** | glm5.3, deepseek-v4, qwen4-max (APIs OpenAI-compatible) | OpenCode, Claude Code, Codex, Copilot CLI |

**En una frase:** a un modelo le preguntas *¿qué harías?*; a un agente con manos le dices *hazlo*. El harness es la capa de gestión: contratos, presupuesto, checkpoints y validación para ambos.

## La interfaz

```python
from melian.adapters.agents.base import AgentTask, IAgentProvider

class MyAgent(IAgentProvider):
    name = "my-agent"

    def run(self, task: AgentTask) -> AgentRunResult:
        ...  # executes the task and returns the result with evidence

    def capabilities(self) -> AgentCapabilities:
        ...
```

**`AgentTask`** — qué, dónde, con qué y durante cuánto:

| Campo | Significado | Gobernanza |
|---|---|---|
| `prompt` | La tarea en lenguaje natural | La especificación del contrato se reduce a esto |
| `model` | El modelo del agente (p. ej. `nan/glm5.3-flash`) | Selección por configuración, no por código |
| `cwd` | Directorio de trabajo | **El worktree del contrato — su sandbox de ficheros** |
| `timeout_s` | Tope de ejecución (600s por defecto) | **Siempre finito: sin bucles eternos** |
| `session` | Id de sesión previa | Reanudación entre checkpoints |
| `env` | Variables de entorno | Credenciales limpias — fuera del prompt y del bus |

**`AgentRunResult`** — `ok` (el estado de salida del proceso del agente), `output`, `exit_code`, `session`, `raw`.

> **Importante:** `ok=True` NO significa que el trabajo sea válido — significa que el agente terminó sin error. La **validez** la deciden las postcondiciones del contrato ejecutadas contra el *efecto* (ficheros, diff, checks). Nunca confíes en lo que el agente *dice* que hizo.

## El modelo de gobernanza

El harness no intenta controlar al agente desde dentro (imposible con agentes CLI); lo controla a través del **entorno**:

1. **Sandbox de ficheros**: el `cwd` de la tarea es el worktree del subcontrato. El agente solo puede romper SU copia del repositorio.
2. **Tiempo**: un `timeout_s` finito y obligatorio — un agente atascado en un bucle muere solo.
3. **Secretos**: las credenciales viajan en `env`, nunca en el prompt (nunca acaban en los logs, en el bus ni en el historial de sesión del agente).
4. **Visibilidad**: cada delegación emite `agent.started` / `agent.completed` / `agent.failed` en el bus — el Watchtower ve el trabajo delegado igual que el interno.
5. **Validación por efecto**: las postcondiciones se ejecutan contra el worktree al completar. El resultado que importa es el diff, no el texto.
6. **Aislamiento**: un agente que falla tumba SU subcontrato, no la noche (`NightSprint` continúa con las tareas restantes).

## Adaptadores incluidos y su estado

| Adaptador | CLI / modo | Estado | Evidencia |
|---|---|---|---|
| `OpenCodeProvider` | `opencode run` (headless) | **SUPPORTED** | Canary E2E real (2026-12-01): editó un fichero en un sandbox vía nan/glm5.3-flash; E2E de fallo con el binario real |
| `CodexProvider` | `codex exec` (`-C`, `-s workspace-write`) | **SUPPORTED** | Canary E2E real (2026-12-01): creó un fichero vía nan/glm5.3-flash usando la API `responses` de un endpoint OpenAI-compatible; ver la nota sobre bwrap |
| `ClaudeCodeProvider` | `claude -p` (`--allowedTools`, `--permission-mode`) | **SUPPORTED** (vía `AnthropicShim`) | Canary E2E real (2026-12-01): editó un fichero usando glm5.3-flash desde un endpoint OpenAI-compatible a través del shim — sin credenciales de Anthropic |
| `CopilotProvider` | `copilot -p` (`--allow-all-tools`, `--no-ask-user`) | **UNVERIFIED** | Sin canary: requiere autenticación de GitHub Copilot. Igual que el anterior |

> **La regla del canary**: sin un canary pasado contra el binario real, el estado es UNVERIFIED — jamás SUPPORTED por afinidad. Instala el CLI, autentícate y corre el canary (crear un fichero trivial en un directorio temporal) antes de usarlo en una noche real.

**Nota Codex/bwrap**: el sandbox `workspace-write` de Codex usa `bwrap` (namespaces de Linux) — falla en WSL/contenedores sin permisos de namespace. En esos entornos el canary usó `danger-full-access` **dentro del worktree del harness** (el sandbox real es entonces el worktree, no bwrap). En CI/máquinas normales, `workspace-write` es el valor por defecto correcto.

**Nota Codex/modelos**: Codex 0.172+ solo habla la API `responses` (`wire_api = "responses"`). Cualquier endpoint OpenAI-compatible que también implemente `/v1/responses` sirve como proveedor de modelos de Codex vía `$CODEX_HOME/config.toml` (`model_providers.<name>` con `base_url` y `env_key`).

**Nota Claude/shim**: Claude Code habla SOLO el dialecto Anthropic (`/v1/messages`). Para endpoints solo-OpenAI existe `AnthropicShim` (`melian/adapters/agents/anthropic_shim.py`): un proxy local en stdlib que traduce la petición, la respuesta, el streaming SSE **y el bucle completo de herramientas** (schemas, tool_use, tool_result). Uso: arranca el shim y, en el `env` de la tarea, fija `ANTHROPIC_BASE_URL=<url del shim>`, un `ANTHROPIC_AUTH_TOKEN` no vacío y `ANTHROPIC_CUSTOM_MODEL_OPTION=<modelo>` (evita la validación de catálogo del CLI). Detalles cazados por el canary: la ruta llega con query string (`?beta=true`), el prompt debe pegarse a `-p` (`--allowedTools` es variádico y se lo tragaría) y sin `--allowedTools` Write queda bloqueado.

**Nota runner/stdin**: el runner compartido cierra el stdin del agente (`DEVNULL`). Un CLI que lea stdin adicional ("Reading additional input from stdin...") se colgaría para siempre con un stdin heredado vivo — hallazgo real del canary de Codex, cubierto por un test de regresión.

### Adaptador incluido: OpenCode

```python
from melian.adapters.agents.opencode import OpenCodeProvider

agent = OpenCodeProvider(
    binary="opencode",              # or the full path
    default_model="nan/glm5.3",     # provider/model format
)
result = agent.run(AgentTask(
    prompt="Add docstrings to the melian/core/bestof.py module",
    cwd="worktrees/C-NIGHT.1",      # the subcontract's worktree
    timeout_s=900.0,
))
```

- **Runner inyectable**: los tests y la CI corren con un runner falso (sin binario, sin red); el runner real es `subprocess` con una lista de argumentos — **sin shell**, inyección imposible.
- **Configuración de modelo**: OpenCode se conecta a cualquier endpoint OpenAI-compatible vía su `opencode.json` (`@ai-sdk/openai-compatible`), con la clave en la configuración de despliegue, no en el código.
- **Canary verificado** (2026-12-01): OpenCode v2.4.3 + `nan/glm5.3-flash` editó un fichero real en un sandbox a través de este adaptador.

### Delegación nocturna

`NightSprint(agent=agent)` delega cada subcontrato al agente: el worktree del hijo como `cwd`, su propio timeout, eventos en el bus y fallos aislados. Sin `agent`, el sprint funciona como siempre con el pipeline de modelos.

## Adaptadores disponibles

```python
from melian.adapters.agents import (
    ClaudeCodeProvider,   # claude -p
    CodexProvider,        # codex exec
    CopilotProvider,      # copilot -p
    OpenCodeProvider,     # opencode run
)

# all share the runner with process-tree kill and closed stdin:
agent = CodexProvider(binary="codex", default_model="gpt-6.2-sol")
r = agent.run(AgentTask(prompt="...", cwd=worktree, timeout_s=900))
```

- `CodexProvider(sandbox="workspace-write")` — el sandbox de Codex coincide con el worktree del contrato; `read-only` para tareas de solo análisis.
- `ClaudeCodeProvider(permission_mode="acceptEdits")` — ediciones sí, prompts interactivos no.
- `CopilotProvider()` — `--allow-all-tools --no-ask-user`: el agente trabaja sin pausas; el sandbox real sigue siendo el worktree.

## Cómo añadir un adaptador nuevo

1. **Crea `melian/adapters/agents/<name>.py`** con una clase `IAgentProvider`:
   - `run(task)` construye la orden del CLI en modo **headless/no interactivo** (p. ej. `codex exec`, `claude -p`, `copilot --allow-all-tools ...`) con `cwd=task.cwd` y `timeout_s=task.timeout_s`.
   - **Runner inyectable** como parámetro del constructor: `(argv, cwd, timeout_s, env) -> (stdout, exit_code)`. Sin shell; argv como lista.
2. **Tests** (`tests/adapters/test_<name>.py`): orden construida correctamente, `cwd`/`timeout`/`env` viajan, los códigos de salida se mapean a `ok`, un prompt malicioso viaja como un solo argv, salida enorme acotada. Copia el shell de `test_opencode.py`.
3. **Canary real** contra el binario real antes de declarar `SUPPORTED` .
4. **Canary de CLI**: una tarea trivial («crea un fichero con contenido X») en un directorio temporal — valida instalación, credenciales y el camino completo.
5. **Documenta** la evidencia del canary en `support_status()` y añade el adaptador a este documento.

## Referencias

- Interfaz: `melian/adapters/agents/base.py`
- OpenCode: `melian/adapters/agents/opencode.py` · tests: `tests/adapters/test_opencode.py`
- Delegación nocturna: `melian/core/night.py` (`_run_delegated`) · tests: `tests/core/test_night_agent.py`
- Ideas de referencia: el aislamiento worktree-por-tarea y los informes legibles por humanos son patrones núcleo en todo el corpus (arXiv 2609.00006).


---

# Orquestación de subcontratos

## Spawn dinámico — `SubagentOrchestrator`

Un contrato ACTIVE puede lanzar subcontratos **en plena ejecución** (no solo el fan-out declarado de `NightSprint`):

```python
from melian.core.orchestrator import (OrchestratorConfig,
                                    SubagentOrchestrator)

orch = SubagentOrchestrator(parent=active, bus=bus, worker=my_worker,
    config=OrchestratorConfig(spawn_budget=30,   # reserve per spawn
                              max_depth=1,       # nesting depth
                              retry_max=2,       # extra retries on failure
                              retry_backoff_s=1.0))
r = orch.spawn(purpose="analyze module X")
# r.ok, r.contract_id ("C-P.1"), r.attempts, r.detail
```

**Reglas:** presupuesto reservado mientras el hijo corre y **liberado al completar** (éxito o fallo — sin fugas); profundidad acotada (`max_depth`, sin recursión infinita); fallo aislado (un hijo muerto no tumba al padre); todo auditado (`subagent.spawned/retry/completed/failed`).

El `worker` es intercambiable: un pipeline de modelos, un agente CLI o código puro.

## RetryPool

`retry_max` reintentos extra tras el intento inicial, con backoff lineal y **coste por intento** tomado del pool del hijo: presupuesto y reintentos se agotan juntos. Cada reintento emite `subagent.retry` con su motivo.

## Comunicación entre contratos — `ContractMailbox`

Los subcontratos permanecen aislados; hablar es **opt-in**:

```python
from melian.core.mailbox import ContractMailbox

mb = ContractMailbox(bus=bus)
mb.subscribe("C-A")            # C-A accepts mail (opt-in)
mb.send(from_id="C-B", to_id="C-A", body={"status": "ready"})
for msg in mb.receive("C-A"):  # receiving is destructive
    ...
```

Sin suscripción no hay entrega (aislamiento preservado), pero el intento queda auditado. Los mensajes son eventos del bus (`mail.sent/delivered/received`) → auditables, con deduplicación por `message_id`, y el buzón es **reconstruible desde el bus persistido** tras un reinicio.


---

# Divide y vencerás — `DivideConquer`

El principio para escalar el trabajo agéntico: una tarea grande se **descompone recursivamente** en subramas, cada subrama corre con **su parte del presupuesto del árbol** y los resultados se **fusionan**.

```python
from melian.core.divide_conquer import (DivideConquer,
                                     DivideConquerConfig, Task)

dc = DivideConquer(
    planner=my_planner,   # task -> [] (atomic) | [subtasks]
    worker=my_worker,     # leaf -> value (code, model, CLI agent)
    merger=my_merger,     # [BranchResult] -> merged value
    bus=bus,
    config=DivideConquerConfig(max_depth=2,   # division levels
                              min_budget=10)) # never split into dead branches

r = dc.solve(Task(purpose="build module X"), budget=100,
             root_id="C-ROOT")
# r.ok, r.value — and the whole tree audited (dc.divided/conquered/merged)
```

**Gobernanza del árbol:** presupuesto repartido por nivel y jamás excedido; `min_budget` falla cerrado (si dividir dejara ramas por debajo del mínimo, la tarea NO se divide — una rama robusta vale más que ramas muertas, y el motivo queda auditado); profundidad acotada (`max_depth`); fallos de rama aislados (llegan al merger como `BranchResult(ok=False)` y la fusión decide); IDs de rama que reflejan el camino (`C-ROOT.1.2`).

**Todo enchufable:** el planner puede ser una regla, una heurística o un LLM — `examples/demo_divide_conquer.py` muestra a glm5.3 planificando de verdad: partió «microservicio de usuarios» en auth/CRUD/tests, subdividió auth en registro/login/JWT y una rama se quedó como hoja por presupuesto insuficiente (fail-closed observable en el bus).


---

# Contabilidad de costes

**La regla innegociable:** cada llamada a un modelo deja un evento `llm.call` en el bus con el **modelo, proveedor y tokens reales** (`input_tokens`, `output_tokens`). No depende de tablas ni de red — es la verdad del sistema.

**El coste en moneda es una aproximación transparente**, calculada desde el `PriceBook`:

```python
from melian.core.costs import PriceBook, CostLedger
from melian.adapters.middleware.cost_recorder import CostRecorder

pb = PriceBook(path="prices.json", bus=bus)   # persisted and editable
pb.set("glm5.3", input_per_m=0.5, output_per_m=1.5)   # USD/M tokens
ledger = CostLedger(bus=bus, pricebook=pb)

pipeline = ProviderPipeline(provider,
    CostRecorder(ledger, model="glm5.3", provider="nan"))
```

- **Modelo desconocido**: se auto-registra con un precio por defecto **marcado `approximate`** y emite `pricing.unknown` (una sola vez) indicándote dónde editar el precio — jamás se inventa precisión.
- **Editable**: `pb.set(...)` con `source="manual"` convierte el precio en exacto; el resumen deja de decir "approx.".
- **Cierre de contrato**: `ledger.close_contract(id)` emite `contract.costs` con desglose por modelo, y `ledger.summary(id).render()` da el informe legible por humanos: llamadas, tokens de entrada/salida, coste por modelo y proveedor.

Ejemplo real (glm5.3 vía nan, precios manuales):
```
Cost of C-DEMO-COSTE: 1 calls, 86 tokens in / 519 out, 0.000821 USD
  - glm5.3 [nan-hermes] 1 calls, 86/519 tokens, 0.000821
```

> El descubrimiento automático de precios en internet es *best-effort* por diseño: la fiabilidad de encontrar el precio de un LLM no es controlable, así que lo garantizado es la aproximación por defecto (marcada como tal) y la edición manual como camino hacia la precisión.
