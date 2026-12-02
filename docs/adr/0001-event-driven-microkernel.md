# ADR-0001: Event-driven architecture with a micro-kernel

> 🌐 **English** · [Español](../es/adr/0001-event-driven-microkernel.md)

- **Status**: Accepted
- **Date**: 2026-11-30

## Context

The harness must orchestrate long-running agentic execution contracts, with day/night sprints where human supervision never blocks execution, support multiple projects and context domes, and remain model/CLI agnostic as well as language/architecture agnostic.

## Decision

Adopt an **event-driven architecture (EDA)** with a minimal core (**micro-kernel**):

- The core (`melian/core`) contains only the contract lifecycle (SMC) and the context hierarchy (CHM), with no dependencies on concrete providers.
- Execution is decoupled through an **event bus**: actors (executors, the observer, human supervision) communicate by publishing and consuming events, never blocking on each other. This implements the asynchronous HOTL required by R2.
- Provider-specific logic (Claude, Copilot, OpenCode, Codex) lives in **adapters** behind the `IModelProvider` interface (Adapter pattern), so adding a provider never touches the core.
- Quality validation and tests (unit/integration/E2E) are externalized into per-project **criterion sources**, executed by the validation framework, not hardcoded in the core.

## Rejected alternatives

- **Synchronous monolithic orchestration**: couples execution to every call and turns human intervention or the observer into bottlenecks.
- **Using an existing orchestrator**: sufficient for prototyping, but it clashes with the code originality requirement and with full agnosticism.

## Consequences

- **Positive**: a small, auditable core; agents and humans integrate as mere event publishers/consumers; adapters and validators are interchangeable.
- **Negative**: EDA adds traceability complexity (events must be correlated per contract) and requires event state persistence from day one.
- **Mitigation**: every event carries `contract_id` as the correlation key, and the Watchtower audits the full flow.
