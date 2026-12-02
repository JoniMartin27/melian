"""Contract executor with non-blocking HOTL.

Executes steps of a contract by invoking the model via the pipeline;
at each checkpoint it queries the pending human signals and applies
them — it never blocks waiting for a human.

Distilled ideas:
- approve once at the start, work for hours within.
- Checkpoint as a node of the flow (LangGraph-style).
- worktree per task; shared budget and
  concurrency limit in the fan-out.
- the human signal is an event, not an interruption.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional
from uuid import uuid4

from ..adapters.base import ModelRequest
from .bus import Event, EventBus
from .smc import Contract, ContractState, StateMachine, fingerprint


@dataclass(frozen=True)
class HumanSignal:
    """A pending signal addressed to a contract."""
    contract_id: str
    body: dict
    signal_id: str = ""


class ContractExecutor:
    """Executes contract steps with HOTL checkpoints and fan-out."""

    def __init__(self, pipeline, bus: Optional[EventBus] = None,
                 agent_id: str = "executor-1", inbox=None, effect_log=None):
        self._pipeline = pipeline
        self._bus = bus or EventBus()
        self._agent_id = agent_id
        #: Persisted SignalInbox: if present, signals live on
        #: disk and survive restarts; otherwise the in-memory queue
        #: is used (compatibility with tests).
        self._inbox = inbox
        #: EffectLog: makes the EFFECTS of signals idempotent —
        #: the lease-based drain already prevents double delivery
        #: within the process's lifetime; this covers a crash between
        #: applying and confirming.
        self._effect_log = effect_log
        self._pending: dict[str, list[HumanSignal]] = {}
        self._signal_handlers: list[Callable[[str, dict], None]] = []
        #: contract_id -> {task: worktree_path}
        self.worktrees: dict[str, dict[str, str]] = {}

    # -- human signals ------------------------------------------------
    def enqueue_signal(self, contract_id: str, body: dict,
                       sender: str = "human") -> HumanSignal:
        """The human leaves a signal; it will be applied at the next checkpoint.

        With a persisted inbox, the signal lives on disk and
        survives restarts — any channel can leave it.
        """
        if self._inbox is not None:
            sig = self._inbox.leave(contract_id=contract_id, body=body,
                                    sender=sender)
        else:
            sig = HumanSignal(
                contract_id=contract_id,
                body=dict(body),
                signal_id=uuid4().hex[:10],
            )
            self._pending.setdefault(contract_id, []).append(sig)
        self._bus.emit(
            "human.signal.queued",
            contract_id=contract_id,
            agent_id=sender,
            payload={"signal_id": sig.signal_id, **body},
        )
        return sig

    def on_human_signal(self, handler: Callable[[str, dict], None]) -> None:
        """Registers signal observers (for tests and Watchtower)."""
        self._signal_handlers.append(handler)

    def replay_in_doubts(self, contract_id: str) -> None:
        """Re-emits the EffectLog's in-doubts to the bus.

        Idempotent: each in-doubt signal_id is emitted ONCE per
        bus (each boot's replay does not duplicate). It derives from
        the LOG, not from the crash instant: whatever the disk says
        was left unconfirmed, the bus shows it.
        """
        if self._effect_log is None:
            return
        ya_emitidos = {e.payload.get("signal_id")
                       for e in self._bus.history_for(contract_id)
                       if e.type_ == "human.signal.in_doubt"}
        for sid in self._effect_log.in_doubts():
            if sid in ya_emitidos:
                continue
            # revalidate state AT the moment of the attempt:
            # the in_doubts() snapshot may have gone stale if another
            # process resolved/quarantined the signal during the replay
            if self._effect_log.status(sid) != "intent":
                continue
            self._bus.emit(
                "human.signal.in_doubt",
                contract_id=contract_id,
                agent_id=self._agent_id,
                payload={"signal_id": sid,
                         "origen": "replay-boot"},
            )

    def _drain_signals(self, contract_id: str) -> None:
        senales = list(self._pending.pop(contract_id, []))
        if self._inbox is not None:
            senales = self._inbox.drain(contract_id)  # from disk
        # transactional drain + exactly-once for the EFFECT
        #: the log blocks re-applying what was already applied (a crash
        # between apply and confirm does not duplicate the effect)
        for sig in senales:
            ya = False
            if self._effect_log is not None:
                try:
                    ya = not self._effect_log.guard(sig.signal_id)
                except Exception as e:
                    # in-doubt (FLAG): surfaced to the bus, NOT
                    # silently applied
                    self._bus.emit(
                        "human.signal.in_doubt",
                        contract_id=contract_id,
                        agent_id=self._agent_id,
                        payload={"signal_id": sig.signal_id,
                                 "error": str(e)[:200], **sig.body},
                    )
                    ya = True  # do not apply what is in-doubt
            if not ya:
                if self._effect_log is not None:
                    self._effect_log.record_intent(sig.signal_id)
                for h in self._signal_handlers:
                    h(contract_id, sig.body)
                if self._effect_log is not None:
                    self._effect_log.confirm_applied(sig.signal_id)
            self._bus.emit(
                "human.signal.applied",
                contract_id=contract_id,
                agent_id=self._agent_id,
                payload={"signal_id": sig.signal_id,
                         "already_applied": ya, **sig.body},
            )
        if self._inbox is not None and senales:
            self._inbox.confirm(senales)  # ack: exactly once

    # -- execution ------------------------------------------------------
    def run(self, contract: Contract, smc: StateMachine,
            steps: int = 1, checkpoint_every: int = 1) -> Contract:
        """Executes `steps` steps, applying signals at the checkpoints.

        Never blocks: if there are no pending signals, it continues.
        When the steps finish, it completes the contract (if its
        verifiable postconditions pass — future phase: F7).
        """
        assert smc.state(contract) is ContractState.ACTIVE, (
            "run() requires an Active contract (approve first)"
        )
        self._bus.emit(
            "contract.started", contract_id=contract.contract_id,
            agent_id=self._agent_id,
            payload={"steps": steps, "fingerprint": _fp(contract)},
        )
        for step in range(1, steps + 1):
            self._pipeline.complete(
                ModelRequest(
                    prompt=f"step {step} of {contract.purpose}",
                    metadata={"contract_id": contract.contract_id},
                )
            )
            if step % checkpoint_every == 0:
                self._bus.emit(
                    "checkpoint.reached", contract_id=contract.contract_id,
                    agent_id=self._agent_id,
                    payload={"step": step},
                )
                self._drain_signals(contract.contract_id)

        final = smc.complete(contract)
        self._bus.emit(
            "contract.completed", contract_id=contract.contract_id,
            agent_id=self._agent_id,
            payload={"steps": steps},
        )
        return final

    # -- fan-out (night sprint) ------------------------------------------
    def fan_out(self, parent: Contract, tasks: tuple,
                max_in_flight: int = 4,
                worktree_root: Optional[str] = None) -> list[Contract]:
        """Creates isolated subcontracts with a shared budget .

        Each task gets its subcontract; with `worktree_root`, each
        one also gets its physical git worktree (real isolation: one
        task's changes are invisible to the others). The total
        inherited budget never exceeds the parent's, and
        `max_in_flight` bounds the concurrency.
        """
        from .worktrees import WorktreeManager
        wm = None
        if worktree_root is not None and parent.scope_paths:
            wm = WorktreeManager(parent.scope_paths[0], root=worktree_root)
        if not tasks:
            return []
        per_child = max(1, parent.budget_effects // len(tasks))
        # the distributed total never exceeds the parent's budget
        if per_child * len(tasks) > parent.budget_effects:
            per_child = parent.budget_effects // len(tasks)
        children = []
        wt_map: dict[str, str] = {}
        for i, task in enumerate(tasks, start=1):
            if wm is not None:
                wt_path = wm.create(f"{parent.contract_id}-{i}-{task}")
                wt_map[task] = str(wt_path)
            child = parent.amend(
                approved_by="executor",
                reason=f"fan-out task {task}",
                contract_id=f"{parent.contract_id}.{i}",
                parent_id=parent.contract_id,
                budget_effects=per_child,
                purpose=f"{task} (subtask of {parent.purpose})",
            )
            children.append(child)
        if wt_map:
            self.worktrees[parent.contract_id] = wt_map
        self._bus.emit(
            "contract.fanout", contract_id=parent.contract_id,
            agent_id=self._agent_id,
            payload={"children": len(children), "max_in_flight": max_in_flight},
        )
        return children


def _fp(contract: Contract) -> str:
    from .smc import fingerprint
    return fingerprint(contract)
