<div align="center">

# Melian

**Preservar, proteger, gobernar: un harness agéntico para contratos de desarrollo con IA de larga duración.**

![License](https://img.shields.io/badge/license-MIT-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Tests](https://img.shields.io/badge/tests-414_pasando-brightgreen)
![Coverage](https://img.shields.io/badge/cobertura-97%25-green)
![CI](https://img.shields.io/badge/CI-GitHub_Actions-green)
![Deps](https://img.shields.io/badge/dependencias-0_(stdlib)-green)

*Llamado como Melian, la Maia que tejió el Cinturón de Melian: una frontera por la que nada pasa sin consentimiento — protección sin dominación.*

**[English](README.md)** — primary README.

</div>

---

## El problema

Delegas trabajo real a agentes de IA. Horas después: el presupuesto se fue, el repo está a medio romper, nadie puede decir qué significa "terminado" y la única puerta de aprobación humana lo bloquea todo.

Los prompts no arreglan esto. **La delegación sin compromiso es ruido** — no se puede gobernar lo que no está comprometido.

## La solución

Melian convierte el trabajo delegado en **contratos ejecutables**: unidades de trabajo con ciclo de vida, presupuesto y criterios de aceptación verificables. Los agentes los ejecutan en sprints diurnos y nocturnos mientras un humano dirige **sin bloquear** — y cada acción deja rastro auditable.

![Demo de Melian: un contrato gobernado del borrador a la liberación](assets/demo.gif)

```python
from melian.core.smc import Contract, Effect, Postcondition, StateMachine, fingerprint

contrato = Contract(
    contract_id="C-0001",
    purpose="añadir docstrings al módulo X",       # para qué
    scope_paths=("./src/x",),                     # dónde
    allowed_effects=(Effect.READ, Effect.WRITE),  # qué puede hacer
    allowed_commands=("pytest",),                  # órdenes exactas
    forbidden_effects=(Effect.PUBLISH,),          # qué NUNCA
    budget_effects=50,                              # cuánto
    expires_at="2026-12-31T23:59:00Z",              # hasta cuándo
    postconditions=(Postcondition(
        id="tests", description="suite en verde",
        check_command="pytest tests/ -q"),),      # cómo sabremos que funcionó
)
print(fingerprint(contrato))                 # los bytes exactos que el humano aprueba
activo = StateMachine().approve(contrato)   # DRAFTING -> ACTIVE
```

## Quickstart

```bash
pip install -e .
python examples/demo_e2e.py        # el ciclo completo de contratos, sin API keys
pytest                             # 414 tests, cero dependencias
```

El demo recorre **el ciclo entero en vivo**: contrato → aprobación con huella → ejecución con checkpoints → señal humana → freno por presupuesto → ampliación firmada → validación independiente → liberación con receipts.

## Qué consigues

- **Contratos, no prompts** — seis preguntas, una huella que el humano aprueba, postcondiciones que deciden el éxito
- **Gobernanza de costes con dientes** — frenos de presupuesto, ampliaciones firmadas, contabilidad por llamada (modelo, proveedor, tokens reales; moneda como aproximación transparente y editable)
- **Noches desatendidas** — fan-out a worktrees aislados, delegación opcional a agentes CLI (OpenCode, Codex, Claude Code), observador de deriva, informe matutino
- **Escalar por descomposición** — subcontratos dinámicos, correo entre contratos, divide-y-vencerás con árboles de presupuesto
- **Seguridad por construcción** — políticas fail-closed, permisos de comandos por sintaxis, cerco de contenido no confiable, kill del árbol de procesos, checkpoints sombra con rewind
- **Agnóstico en todo** — cualquier endpoint OpenAI-compatible, cuatro adaptadores de agentes CLI, jueces de decisión conectables

## ¿Por qué no un framework?

Ningún runtime agéntico de producción usa un framework agéntico de propósito general — **0 de los 11 harnesses** auditados en el estudio fuente-de-código del campo ([arXiv 2609.00006](https://arxiv.org/abs/2609.00006)). Melian va más allá: **cero dependencias, stdlib puro**, cada patrón construido desde cero y cubierto por tests.

| | Frameworks agénticos | Melian |
|---|---|---|
| Árbol de dependencias | Grande | **0 (solo stdlib)** |
| Unidad de compromiso | Prompts | **Contratos: ciclo de vida + huella** |
| Control de coste | Contadores de tokens | **Frenos + ampliaciones firmadas + contabilidad** |
| Trabajo desatendido | Bucles de retry | **Sprints nocturnos, aislamiento por worktree, observador** |
| Validación | Tus tests | **Postcondiciones + validación independiente** |
| Evidencia | Benchmarks de otros | **[Experimentos propios, datos crudos en el repo](experiments/RESULT.md)** |

## Adaptadores (enchufa, no reescribas)

**Modelos** — cualquier endpoint OpenAI-compatible; el modelo es configuración, no código.

**Agentes con manos** — agentes CLI de código, gobernados: sandbox de worktree, timeout duro, kill del árbol si se cuelgan, salidas cercadas como no confiables:

| Adaptador | Estado | Evidencia |
|---|---|---|
| OpenCode | **SUPPORTED** | Canary E2E real: editó un fichero en sandbox vía un endpoint de modelos propio |
| Codex | **SUPPORTED** | Canary E2E real: creó un fichero vía la API responses |
| Claude Code | **SUPPORTED** | Canary E2E real vía el shim Anthropic→OpenAI incluido — sin credenciales de Anthropic |
| Copilot CLI | UNVERIFIED | Sintaxis verificada contra la doc oficial; el canary requiere login interactivo |

**Juicios** — decisiones tipadas (elegir / booleano) con probabilidades para las micro-decisiones del propio harness, con una cascada de confianza **validada empíricamente** (juez barato primero, modelo caro solo si la confianza es baja — ver el [experimento](experiments/RESULT.md)).

El soporte se gana con canaries, nunca se declara.

## Documentación

Organizada por [Diátaxis](https://diataxis.fr):

- 🎓 **[Tutorial](docs/es/tutorial/)** — tu primer ciclo gobernado, paso a paso
- 🛠 **[Guías how-to](docs/es/how-to/)** — conectar un modelo, correr un sprint nocturno, delegar en agentes, gobernar costes, operar la superficie HTTP…
- 📖 **[Referencia](docs/es/reference/)** — el índice completo de API
- 💭 **[Explicación](docs/es/explanation/)** — por qué contratos, arquitectura, orquestación + [ADRs](docs/es/adr/)

## Estado

**Alpha** — completo en su núcleo; camino a la fase de Validación (revisión independiente, canaries externos) antes de cualquier 1.0.

## Contribuir

Ver [CONTRIBUTING.md](CONTRIBUTING.md). ¿Primera vez? Hay una ruta de 5 pasos.

## Licencia

[MIT](LICENSE)
