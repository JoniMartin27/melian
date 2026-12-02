# How-to: govern costs

> 🌐 **English** · [Español](../es/how-to/govern-costs.md)

Three layers, all measured:

**1. The brake** — `BudgetSentinel` middleware vetoes calls beyond the contract's remaining budget; recovery requires a **signed extension** (`ledger.extend(..., approved_by, reason, fingerprint)` — no signature, no resumption).

**2. The accounting** — every call emits `llm.call` (model, provider, **real tokens** — unconditional) plus the currency cost from the `PriceBook` (persisted, user-editable; unknown models get a *marked approximate* default + a `pricing.unknown` event).

**3. The report** — at close: `costs.close_contract(id)` emits `contract.costs` with the per-model breakdown; `summary(id).render()` gives the human-readable totals.

See [connect a model](connect-a-model.md) for the full pipeline wiring.
