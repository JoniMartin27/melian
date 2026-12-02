"""GovernedRunner: governed work actions.

.. note::
   Component of **Melian** (open source standard). It closes
  : the agent's work on the project
   (tests, commits, deploy...) goes through the policy gate and is
   audited on the bus — the Watchtower gets to see the REAL work,
   not just the reviewer's.

Typical use
-----------
>>> runner = GovernedRunner(bus=bus, policy_engine=PolicyEngine(policy))
>>> result = runner.action(
...     "run_tests", lambda: subprocess.run(["pytest"]).returncode,
...     contract_id="C-001", context={"step": "verification"})

Or from the CLI (instruments an arbitrary command):

.. code-block:: bash

   melian-govern --contract C-001 --action "pytest" -- pytest tests/ -q

Design
------
- **Fail-closed**: a DENY action is cut off before the
  function runs — the bus records `action.denied` and nothing more.
- **REQUIRE_APPROVAL** requires `approved_by` in the context (the human
  signature in the same spirit as the Sentinel's amendments).
- Function failures are recorded as `action.failed` with the error —
  without failure events there is no observable drift.
- With no policy configured, all actions pass — but they are ALWAYS
  audited on the bus.
"""
from __future__ import annotations

from typing import Callable, Optional

from .bus import EventBus
from .policy import Action, PolicyDecision, PolicyEngine


class PolicyDenied(Exception):
    """The action was vetoed by the gate: NOTHING was executed."""

    def __init__(self, decision: PolicyDecision):
        self.decision = decision
        super().__init__(
            f"action denied by rule '{decision.rule_name}': "
            f"{decision.reason or 'policy'}"
        )


class NeedsApproval(Exception):
    """The action requires human approval: approved_by is missing."""

    def __init__(self, decision: PolicyDecision):
        self.decision = decision
        super().__init__(
            f"action '{decision.reason or 'sensitive'}' requires "
            f"approval: pass approved_by=<human> in the context"
        )


class StuckError(Exception):
    """The contract has N consecutive failures: it is STUCK.

    Aborting is cheaper than spinning (Rec-18, arXiv 2609.00006:
    "the cheap caps, which cost a dozen lines"). The action.stuck
    event stays on the bus for the Watchtower.
    """


class GovernedRunner:
    """Executes actions under policy and with audit on the bus.

    Parameters
    ----------
    bus
       The EventBus (shared with contracts and Watchtower).
    policy_engine
       Policy engine. Optional: without it, everything passes
       but is still audited.
    agent_id
       Identity of the acting agent.
    """

    def __init__(self, bus: Optional[EventBus] = None,
                 policy_engine: Optional[PolicyEngine] = None,
                 agent_id: str = "hermes-1",
                 max_consecutive_failures: int = 5,
                 window_size: int = 20,
                 failure_ratio: float = 0.8,
                 success_validator: Optional[Callable] = None):
        if max_consecutive_failures < 1:
            raise ValueError("max_consecutive_failures >= 1")
        if window_size < 2:
            raise ValueError("window_size >= 2")
        if not 0.0 < failure_ratio <= 1.0:
            raise ValueError("failure_ratio in (0, 1]")
        self._bus = bus or EventBus()
        self._policy = policy_engine
        self._agent_id = agent_id
        #: stuck-detector: TWO stuck signals per
        #: contract, whichever fires first:
        #: 1. streak: N CONSECUTIVE failures (cap);
        #: 2. window: of the last W actions, failure in >= ratio.
        #: Success only resets the streak if it passes the validator
        #:.
        self.max_consecutive_failures = max_consecutive_failures
        self.window_size = window_size
        self.failure_ratio = failure_ratio
        self.success_validator = success_validator
        self._consecutive_failures: dict = {}
        self._window: dict = {}          # contract -> deque of bool

    def _note_outcome(self, contract_id: str, ok: bool) -> None:
        """Records the outcome in the contract's sliding window."""
        from collections import deque
        w = self._window.setdefault(contract_id, deque(maxlen=self.window_size))
        w.append(ok)

    def _check_window(self, contract_id: str, name: str) -> None:
        """Signal 2: high failure ratio in the window =
        STUCK even if the streak is never long."""
        w = self._window.get(contract_id)
        if not w or len(w) < self.window_size:
            return   # incomplete window: no signal
        fallos = sum(1 for ok in w if not ok)
        if fallos / len(w) >= self.failure_ratio:
            self._bus.emit(
                "action.stuck", contract_id=contract_id,
                agent_id=self._agent_id,
                payload={"action": name, "failures_in_window": fallos,
                         "window": len(w), "signal": "window-ratio"},
            )
            raise StuckError(
                f"{contract_id} STUCK: {fallos}/{len(w)} failures in "
                f"the window (ratio >= {self.failure_ratio})")

    def action(self, name: str, fn: Callable[[], object], *,
               contract_id: str, context: Optional[dict] = None) -> object:
        """Executes `fn` as the governed action `name` of `contract_id`.

        Order of guarantees:
        1. Policy evaluates (action=name, contract_id, **context):
           DENY -> PolicyDenied without executing; REQUIRE_APPROVAL
           without approved_by -> NeedsApproval without executing.
        2. `action.started` to the bus.
        3. `fn()` — its exception is recorded as action.failed and
           RE-RAISED (we do not swallow errors: we surface them).
        4. `action.completed` to the bus with the result.
        """
        context = dict(context or {})
        context.setdefault("action", name)
        context.setdefault("contract_id", contract_id)

        if self._policy is not None:
            decision = self._policy.evaluate(agent_id=self._agent_id, **context)
            if decision.action is Action.DENY:
                self._bus.emit(
                    "action.denied", contract_id=contract_id,
                    agent_id=self._agent_id,
                    payload={"action": name, "rule": decision.rule_name},
                )
                raise PolicyDenied(decision)
            if decision.action is Action.REQUIRE_APPROVAL:
                if not context.get("approved_by"):
                    raise NeedsApproval(decision)

        self._bus.emit(
            "action.started", contract_id=contract_id,
            agent_id=self._agent_id,
            payload={"action": name, **{k: v for k, v in context.items()
                                        if k not in ("action", "contract_id")}},
        )
        try:
            result = fn()
        except Exception as e:
            self._bus.emit(
                "action.failed", contract_id=contract_id,
                agent_id=self._agent_id,
                payload={"action": name, "error": str(e)[:200]},
            )
            # stuck-detector: streak and window
            self._note_outcome(contract_id, ok=False)
            n = self._consecutive_failures.get(contract_id, 0) + 1
            self._consecutive_failures[contract_id] = n
            if n >= self.max_consecutive_failures:
                self._bus.emit(
                    "action.stuck", contract_id=contract_id,
                    agent_id=self._agent_id,
                    payload={"action": name,
                             "consecutive_failures": n,
                             "signal": "streak"},
                )
                raise StuckError(
                    f"{contract_id} STUCK: {n} consecutive failures "
                    f"(cap {self.max_consecutive_failures})")
            self._check_window(contract_id, name)
            raise
        self._bus.emit(
            "action.completed", contract_id=contract_id,
            agent_id=self._agent_id,
            payload={"action": name,
                     "result": str(result)[:120] if result is not None else ""},
        )
        # a VALIDATED success resets the streak; without a validator,
        # any return without exception counts (compatibility)
        ok_validado = True
        if self.success_validator is not None:
            try:
                ok_validado = bool(self.success_validator(result))
            except Exception:   # noqa: BLE001 — broken validator
                ok_validado = False
        self._note_outcome(contract_id, ok=ok_validado)
        if ok_validado:
            self._consecutive_failures.pop(contract_id, None)
        else:
            # pseudo-success: counts as a failure for the detector
            n = self._consecutive_failures.get(contract_id, 0) + 1
            self._consecutive_failures[contract_id] = n
            if n >= self.max_consecutive_failures:
                self._bus.emit(
                    "action.stuck", contract_id=contract_id,
                    agent_id=self._agent_id,
                    payload={"action": name,
                             "consecutive_failures": n,
                             "signal": "unvalidated-success"})
                raise StuckError(
                    f"{contract_id} STUCK: {n} unvalidated successes")
            self._check_window(contract_id, name)
        return result
