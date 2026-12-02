# ADR-0002: Context domes — isolation, bounding, and precedence

> 🌐 **English** · [Español](../es/adr/0002-context-domes.md)

- **Status**: Accepted
- **Date**: 2026-11-30
- **Requirements**: R5 (multi-project with domes), R9 (criterion sources)

## Context

The harness must manage multiple projects with multiple repositories and multiple context domes each, without cross-contamination. Domes are knowledge containers (rules, decisions, documentation, validation criteria) that are dynamically injected into the agent's context depending on the task scope.

The research yielded five converging signals:

- From the Engram project: "the cost of a new session is you re-explaining decisions" — the dome exists so the agent consults before asking.
- bounded memory that **never truncates silently** — overflow is an explicit error that forces consolidation.
- one writer per state — no cross-process contamination.
- criterion sources adopt the **SKILL.md format (agentskills.io)** with hierarchical load precedence.
- governed knowledge domes with trust-gates.

## Decision

1. **A dome is a directory of plain files** (`cupula.yaml` + SKILL.md skills + criterion documents), versioned in git. No database: plain text is the truth.

2. **Load precedence hierarchy** (most specific wins):
   `Global → Project → Repo → Dome`. A skill with the same name at two levels is resolved by the one closest to the task scope. Resolution is verifiable in tests (deterministic precedence).

3. **Explicit bounding with an error**: each dome declares `max_context_chars`. A load that exceeds the limit raises `DomeOverflowError` with a per-source size breakdown — it **never truncates silently**. The agent (or the human) must consolidate: merge, summarize, or prune entries, then retry.

4. **Scope-based injection**: `CHM.resolve(task_scope) -> ContextPayload` assembles the injectable context for a specific task: only the domes that apply to that scope, with skills resolved by precedence, validated against the total limit.

5. **Criterion sources are SKILL.md skills**: files with YAML frontmatter (`name`, `description`, `maturity`) and a markdown body. `maturity` is mandatory and accepts `verified | unverified` — a criterion aligned with SkillEvaluator (maturity = certified tests).

6. **One writer per dome**: the write API (`Dome.write`) is single and records who writes; internal state is not shared across processes without going through it.

## Rejected alternatives

- **A database or binary store**: breaks the auditable plain-text principle and makes diff/review harder (F8).
- **Automatic truncation at the limit**: silently loses criterion; forced consolidation preserves knowledge quality.
- **Skills in a proprietary format**: agentskills.io is already the de facto standard, validated 4 times in the research; a bespoke one would isolate the harness from the ecosystem.

## Consequences

- **Positive**: isolation verifiable by test; bounded context = controlled cost (synergy with R4); criteria portable across harnesses; overflow teaches exactly what to consolidate.
- **Negative**: the agent must actively manage the size of its domes (a discipline cost); precedence adds resolution complexity.
- **Mitigation**: the overflow error includes the per-source breakdown so consolidating is mechanical; precedence is validated in deterministic-resolution tests.
