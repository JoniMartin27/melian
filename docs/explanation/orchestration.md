# Orchestration: subcontracts, mailboxes and divide-and-conquer

> 🌐 **English** · [Español](../es/explanation/orchestration.md)

Three layers of scaling agent work: **dynamic subcontracts** (spawn at any point in a cycle, budget reserved-then-released, depth-capped, fail-isolated), **inter-contract mail** (opt-in, auditable, rebuildable from the bus — isolation preserved), and **divide-and-conquer** (planner/worker/merger, budget split per tree level, fail-closed minimum budget). Each layer is E2E-verified; see `tests/core/test_orchestrator.py`, `test_mailbox.py` and `test_divide_conquer.py`, and the demo with a real LLM planner (`examples/demo_divide_conquer.py`).
