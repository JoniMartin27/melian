> 🌐 [English](../../how-to/govern-costs.md) · **Español** — la versión inglesa es la autoritativa

# How-to: gobernar costes

Tres capas, todas medidas:

**1. El freno** — el middleware `BudgetSentinel` veta las llamadas que superan el presupuesto restante del contrato; la recuperación exige una **ampliación firmada** (`ledger.extend(..., approved_by, reason, fingerprint)` — sin firma, no hay reanudación).

**2. La contabilidad** — cada llamada emite `llm.call` (modelo, proveedor, **tokens reales** — incondicional) más el coste en moneda del `PriceBook` (persistente, editable por el usuario; los modelos desconocidos reciben un precio por defecto *marcado como aproximado* + un evento `pricing.unknown`).

**3. El informe** — al cerrar: `costs.close_contract(id)` emite `contract.costs` con el desglose por modelo; `summary(id).render()` entrega los totales legibles por un humano.

Ver [conectar un modelo](connect-a-model.md) para el cableado completo del pipeline.
