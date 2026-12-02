# Orquestación: subcontratos, buzones y divide-y-vencerás

> 🌐 [English](../../explanation/orchestration.md) · **Español** — la versión inglesa es la autoritativa

Tres capas para escalar el trabajo de los agentes: **subcontratos dinámicos** (se generan en cualquier punto de un ciclo, presupuesto reservado y luego liberado, límite de profundidad, aislamiento de fallos), **correo entre contratos** (opt-in, auditable, reconstruible desde el bus — el aislamiento se preserva), y **divide-y-vencerás** (planificador/trabajador/fusor, reparto de presupuesto por nivel del árbol, presupuesto mínimo fail-closed). Cada capa está verificada E2E; ver `tests/core/test_orchestrator.py`, `test_mailbox.py` y `test_divide_conquer.py`, y el demo con un planificador LLM real (`examples/demo_divide_conquer.py`).
