"""SubagentOrchestrator: dynamic spawn with retry.

.. note::
   Component of **Melian**. Turns NightSprint's static
   fan-out into real orchestration: a contract can
   spin up subcontracts **mid-execution**, talk to
   them (Mailbox) and retry the ones that fail.

Governance rules
--------------------
- **Inherited, bounded budget**: each spawn reserves from the
  parent's REMAINING budget; with no budget left, it is rejected
  (fail-closed, never debt).
- **Bounded depth**: `max_depth` cuts recursion — a
  child cannot spawn grandchildren beyond it.
- **Retry with cost**: each retry consumes budget from the
  subcontract's pool; once attempts are exhausted, it stays failed
  (auditable on the bus).
- **Isolation**: a subcontract's failure does not take down the
  parent; `subagent.failed` stays on the bus with its detail.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from .bus import EventBus
from .smc import Contract, ContractState, Effect, StateMachine


@dataclass(frozen=True)
class OrchestratorConfig:
    """Orchestrator policy (declared by the parent contract)."""

    #: budget each spawn reserves from the parent
    spawn_budget: int = 10
    #: maximum nesting depth (1 = direct children only)
    max_depth: int = 1
    #: retries per subcontract before definitive failure
    retry_max: int = 0
    #: wait between retries (linear backoff; 0 in tests)
    retry_backoff_s: float = 1.0


@dataclass(frozen=True)
class SpawnResult:
    """Result of a spawn (or of its retries)."""

    ok: bool
    contract_id: str
    detail: str = ""
    attempts: int = 1


#: depth by contract_id (spawn records it; the child orchestrator
#: reads it when constructing itself — bounded recursion without
#: touching the frozen dataclass)
_DEPTH: dict[str, int] = {}


#: signature of a subcontract's worker: (child contract) -> text
Worker = Callable[[Contract], str]


class SubagentOrchestrator:
    """Spins up dynamic subcontracts under a parent (see module).

    Parameters
    ----------
    parent
       The active contract that orchestrates.
    bus
       Bus where everything is audited (spawn/retry/complete/fail).
    worker
       The function that executes the subcontract — whatever the
       integrator wants: a model pipeline, CLI agent, code.
    config
       Budget/depth/retry policy.
    """

    def __init__(self, parent: Contract, bus: EventBus, worker: Worker,
                 config: Optional[OrchestratorConfig] = None):
        if parent.state is not ContractState.ACTIVE:
            raise ValueError(
                f"the parent must be ACTIVE (it is {parent.state})")
        self._parent = parent
        self._bus = bus
        self._worker = worker
        self._cfg = config or OrchestratorConfig()
        self._smc = StateMachine()
        self._seq = 0
        self._spent = 0          # budget already reserved
        #: depth of this parent (0 = root); recorded at spawn
        self._depth = _DEPTH.get(parent.contract_id, 0)

    # -- API ----------------------------------------------------------------
    def spawn(self, purpose: str) -> SpawnResult:
        """Spins up a child subcontract and executes it (with retries).

        Fail-closed on budget and depth; fail-isolated on
        execution: the child's failure does not break the parent.
        """
        if self._depth + 1 > self._cfg.max_depth:
            return SpawnResult(
                ok=False, contract_id="-",
                detail=(f"maximum depth reached "
                        f"({self._cfg.max_depth})"))
        if self._spent + self._cfg.spawn_budget > self._parent.budget_effects:
            return SpawnResult(
                ok=False, contract_id="-",
                detail=(f"budget exhausted: "
                        f"{self._parent.budget_effects - self._spent} left, "
                        f"spawn costs {self._cfg.spawn_budget}"))
        self._spent += self._cfg.spawn_budget   # reservation counted NOW

        self._seq += 1
        child_id = f"{self._parent.contract_id}.{self._seq}"
        # a NEW child in DRAFTING with the limits inherited from the parent
        # (amend over ACTIVE inherits ACTIVE and approve requires DRAFTING)
        child = Contract(
            contract_id=child_id,
            purpose=f"{purpose} (spawn of {self._parent.contract_id})",
            scope_paths=self._parent.scope_paths,
            allowed_effects=self._parent.allowed_effects,
            allowed_commands=self._parent.allowed_commands,
            forbidden_effects=self._parent.forbidden_effects,
            budget_effects=self._cfg.spawn_budget,
            expires_at=self._parent.expires_at,
            postconditions=self._parent.postconditions,
            parent_id=self._parent.contract_id,
        )
        # propagate the depth: frozen dataclasses do not accept
        # dynamic attributes that survive replace(), so it is kept
        # in an ORCHESTRATOR-side registry by contract_id
        # (the child orchestrator reads it when constructing itself)
        _DEPTH[child_id] = self._depth + 1
        activo = self._smc.approve(child)
        self._bus.emit("subagent.spawned", contract_id=child_id,
                       agent_id="orchestrator",
                       payload={"purpose": purpose,
                                "budget": self._cfg.spawn_budget,
                                "parent": self._parent.contract_id})

        # execute with retries; each attempt costs from the pool
        resultado = self._execute_with_retries(activo, purpose)
        return resultado

    # -- internals -----------------------------------------------------------
    def _execute_with_retries(self, activo: Contract,
                              purpose: str) -> SpawnResult:
        """Executes the subcontract; ALWAYS releases the reservation
        when it finishes (success or failure) — a dead child does not
        retain the parent's budget."""
        child_id = activo.contract_id
        try:
            return self._run_attempts(activo, purpose)
        finally:
            # release the reservation and clean up the depth registry
            # (no orphans piling up)
            self._spent -= self._cfg.spawn_budget
            _DEPTH.pop(child_id, None)

    def _run_attempts(self, activo: Contract,
                      purpose: str) -> SpawnResult:
        child_id = activo.contract_id
        pool = activo.budget_effects
        attempts = 0
        while True:
            attempts += 1
            costo = 1  # one budget unit per attempt
            if costo > pool:
                self._smc.fail(activo, reason="pool budget exhausted")
                self._bus.emit(
                    "subagent.failed", contract_id=child_id,
                    agent_id="orchestrator",
                    payload={"detail": "pool budget exhausted",
                             "attempts": attempts - 1})
                return SpawnResult(
                    ok=False, contract_id=child_id,
                    detail="retries exhausted: no budget",
                    attempts=attempts - 1)
            pool -= costo
            try:
                salida = self._worker(activo)
                completado = self._smc.complete(activo)
                self._bus.emit(
                    "subagent.completed", contract_id=child_id,
                    agent_id="orchestrator",
                    payload={"attempts": attempts,
                             "output": str(salida)[:200]})
                return SpawnResult(
                    ok=True, contract_id=child_id,
                    detail=str(salida)[:200], attempts=attempts)
            except Exception as e:  # noqa: BLE001 — isolation
                # attempt consumed: attempts is the number of times
                # the worker has run (starting at 1)
                if attempts >= self._cfg.retry_max + 1:
                    self._smc.fail(
                        activo,
                        reason=f"retries exhausted: {e}"[:200])
                    self._bus.emit(
                        "subagent.failed", contract_id=child_id,
                        agent_id="orchestrator",
                        payload={"detail": f"retries exhausted: {e}"[:200],
                                 "attempts": attempts})
                    return SpawnResult(
                        ok=False, contract_id=child_id,
                        detail=f"retries exhausted: {e}"[:200],
                        attempts=attempts)
                self._bus.emit(
                    "subagent.retry", contract_id=child_id,
                    agent_id="orchestrator",
                    payload={"attempt": attempts + 1,
                             "reason": str(e)[:200]})
                if self._cfg.retry_backoff_s:
                    time.sleep(self._cfg.retry_backoff_s * attempts)
