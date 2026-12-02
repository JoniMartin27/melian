> 🌐 [English](../../how-to/use-governed-cli.md) · **Español** — la versión inglesa es la autoritativa

# How-to: usar el CLI gobernado

Ejecuta cualquier orden como una acción de contrato auditada — el propio trabajo del harness pasa por aquí.

```bash
melian-govern \
    --contract C-0001 \
    --action "run-tests" \
    --bus .melian/C-0001.jsonl \
    -- pytest tests/ -q
```

Qué ocurre:
1. `action.started` llega al bus (contrato, agente, nombre de la acción)
2. La orden se ejecuta con **stdin cerrado** y **kill del árbol de procesos** al agotarse el timeout — sin procesos huérfanos, sin cuelgues por stdin
3. `action.completed` (o `.failed`) registra el resultado y el código de salida

## Con un motor de políticas

Pasa un fichero de políticas y la puerta decide antes de ejecutar nada: un `deny` falla cerrado, `require_approval` exige una firma, todo queda auditado:

```bash
melian-govern --policy policies/my-policy.yaml --contract C-0001 \
    --action "git-commit" --bus .melian/C-0001.jsonl -- \
    sh -c "git add -A && git commit -m '…'"
```

## El detector de bloqueos

Los fallos consecutivos por contrato disparan `action.stuck` y abortan (configurable); una ratio de fallos en ventana deslizante caza los bucles oscilantes que nunca encadenan. El éxito solo reinicia la racha si pasas un `success_validator`.
