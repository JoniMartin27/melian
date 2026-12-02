> 🌐 [English](../../tutorial/first-cycle.md) · **Español** — la versión inglesa es la autoritativa

# Tutorial: tu primer sprint nocturno

*Esto es una lección — vas a construir algo real, paso a paso. ~20 minutos.*

Al terminar habrás ejecutado un ciclo de trabajo gobernado completo: un contrato, frenos de presupuesto, señales humanas y un informe matutino — todo el propósito del harness, experimentado desde fuera.

## 0. Requisitos previos

```bash
git clone https://github.com/PDasilva22/melian.git
cd melian
python3 -m pytest tests/ -q   # 419 green = healthy checkout
```

## 1. Ejecuta el demo del ciclo completo (no hacen falta API keys)

```bash
python3 examples/demo_e2e.py
```

Observa la salida: un contrato se redacta, se le calcula la huella, se aprueba, se ejecuta con checkpoints, se frena por presupuesto, se amplía con una firma, se valida y se libera. Esta es la anatomía de cada ciclo que el harness ejecuta.

## 2. Escribe tu propio contrato

Crea `my_first_contract.py`:

```python
from melian.core.smc import Contract, Effect, Postcondition, StateMachine, fingerprint

contract = Contract(
    contract_id="C-LEARN-1",
    purpose="learn the contract shape",
    scope_paths=("./",),
    allowed_effects=(Effect.READ, Effect.WRITE),
    allowed_commands=("echo",),
    forbidden_effects=(Effect.PUBLISH,),
    budget_effects=20,
    expires_at="2026-12-31T23:59:00Z",
    postconditions=(Postcondition(id="ok", description="always ok",
                                  check_command="echo ok"),),
)
print("fingerprint:", fingerprint(contract))
active = StateMachine().approve(contract)
print("state:", active.state)
```

Ejecútalo. Fíjate: **las seis preguntas** (por qué/dónde/qué/nunca/cuánto/hasta cuándo) y que la huella cambia si cambias *cualquier cosa* — eso es lo que aprueba un humano: los bytes exactos.

## 3. Deja una señal humana

Las señales son cómo diriges un contrato en ejecución sin bloquearlo:

```python
from melian.core.signals import SignalInbox

inbox = SignalInbox(".melian/inbox.jsonl")
inbox.leave(contract_id="C-LEARN-1",
            body={"direction": "focus on tests first"}, sender="you")
```

El ejecutor drena el buzón en cada checkpoint y aplica las señales — HOTL (human-on-the-loop), nunca un prompt bloqueante.

## 4. Ejecuta una acción gobernada

```bash
melian-govern --contract C-LEARN-1 --action "run-tests" \
    --bus .melian/tutorial-bus.jsonl -- echo "governed!"
```

Ahora abre `.melian/tutorial-bus.jsonl`: ahí están los eventos `action.started` y `action.completed` — este es el rastro de auditoría que deja cada unidad de trabajo en este sistema.

## 5. Qué sigue

- [How-to: ejecutar un sprint nocturno real](../how-to/run-a-night-sprint.md)
- [How-to: conectar un modelo real](../how-to/connect-a-model.md)
- [Explicación: por qué contratos](../../explanation/why-contracts.md)
