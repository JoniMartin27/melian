"""Watchtower.

Observer service that consumes the event bus, detects drift in
contract execution and acts by publishing actions through the bus
itself. It does no development work: it audits.

Distilled ideas:
- ratel: read traces, detect failures, act.
- the audit consults history.
- every finding carries attribution (contract + agent).
loop = HALT; spend without progress = REPLAN; stalled =
  NOTIFY_HUMAN.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from ..core.bus import Event, EventBus


class WatchtowerAction(str, Enum):
    REPLAN = "replan"
    HALT = "halt"
    NOTIFY_HUMAN = "notify_human"


#: threshold of identical repetitions that indicates a loop
_LOOP_THRESHOLD = 10
#: attempts with cost but no checkpoints, indicating spend without progress
_SPEND_NO_PROGRESS_THRESHOLD = 8


@dataclass(frozen=True)
class Finding:
    """Drift finding with attribution."""
    kind: str              # loop | spend_no_progress | stalled
    contract_id: str
    agent_id: str
    detail: str


@dataclass(frozen=True)
class WatchtowerVerdict:
    """Action decided for a finding."""
    finding: Finding
    action: WatchtowerAction


class Watchtower:
    """Periodic observer of the bus.

    `scan()` analyzes the history and returns findings; `enforce()`
    decides and publishes the action through the bus (watchtower.*).
    The real periodic loop (cron/daemon) will be wired up in the
    integration; the logic is pure and testable.
    """

    def __init__(self, bus: EventBus,
                 on_action: Optional[Callable[[WatchtowerVerdict], None]] = None):
        self._bus = bus
        self._on_action = on_action

    # -- analisis -------------------------------------------------------
    def scan(self, stale_after_minutes: int = 120) -> list[Finding]:
        findings: list[Finding] = []
        history = self._bus._history  # acceso de solo lectura al historial
        by_contract: dict[str, list[Event]] = {}
        for e in history:
            by_contract.setdefault(e.contract_id, []).append(e)

        for contract_id, events in by_contract.items():
            findings.extend(self._find_loops(contract_id, events))
            has_loop = any(f.kind == "loop" and f.contract_id == contract_id
                           for f in findings)
            # a loop already implies spend without progress: do not duplicate
            if not has_loop:
                findings.extend(self._find_spend_no_progress(contract_id, events))
            findings.extend(self._find_stalled(contract_id, events, stale_after_minutes))
        return findings

    @staticmethod
    def _find_loops(contract_id: str, events: list[Event]) -> list[Finding]:
        """The same (type, payload) repeated many times = loop."""
        counts: dict[tuple, list[str]] = {}
        for e in events:
            key = (e.type_, tuple(sorted(e.payload.items())))
            counts.setdefault(key, []).append(e.agent_id)
        out = []
        for (type_, _), agents in counts.items():
            if len(agents) >= _LOOP_THRESHOLD:
                out.append(Finding(
                    kind="loop", contract_id=contract_id, agent_id=agents[-1],
                    detail=f"{len(agents)} identical repetitions of '{type_}'",
                ))
        return out

    @staticmethod
    def _find_spend_no_progress(contract_id: str, events: list[Event]) -> list[Finding]:
        attempts = [e for e in events if e.type_ == "step.attempted"]
        checkpoints = [e for e in events if e.type_ == "checkpoint.reached"]
        out = []
        if len(attempts) >= _SPEND_NO_PROGRESS_THRESHOLD and not checkpoints:
            coste = sum(a.payload.get("cost", 0) for a in attempts)
            out.append(Finding(
                kind="spend_no_progress", contract_id=contract_id,
                agent_id=attempts[-1].agent_id,
                detail=f"{len(attempts)} attempts with cost {coste} and 0 checkpoints",
            ))
        return out

    @staticmethod
    def _find_stalled(contract_id: str, events: list[Event],
                      stale_after: int) -> list[Finding]:
        if not events:
            return []
        last = max(e.timestamp for e in events)
        age_min = (time.time() - last) / 60
        if age_min >= stale_after:
            return [Finding(
                kind="stalled", contract_id=contract_id,
                agent_id=events[-1].agent_id,
                detail=f"no events for {age_min:.0f} min",
            )]
        return []

    # -- ejecucion de acciones --------------------------------------------
    def enforce(self, findings: list[Finding]) -> list[WatchtowerVerdict]:
        verdicts = []
        for f in findings:
            action = self._decide(f)
            verdict = WatchtowerVerdict(finding=f, action=action)
            verdicts.append(verdict)
            # act through the bus, not outside it
            self._bus.emit(
                f"watchtower.{action.value}",
                contract_id=f.contract_id,
                agent_id="watchtower",
                payload={"kind": f.kind, "detail": f.detail,
                         "subject_agent": f.agent_id},
            )
            if self._on_action:
                self._on_action(verdict)
        return verdicts

    @staticmethod
    def _decide(f: Finding) -> WatchtowerAction:
        return {
            "loop": WatchtowerAction.HALT,
            "spend_no_progress": WatchtowerAction.REPLAN,
            "stalled": WatchtowerAction.NOTIFY_HUMAN,
        }.get(f.kind, WatchtowerAction.NOTIFY_HUMAN)

    # -- consulta historica ------------------------------------------
    def historical_cost_of_loops(self) -> float:
        """Accumulated cost of step.attempted over the whole history.

        An audit approximation: how much the attempts cost (including
        those that ended in loop patterns). With real FTS over the
        durable store it will be refined per exact pattern.
        """
        total = 0.0
        for e in self._bus._history:
            if e.type_ == "step.attempted":
                total += float(e.payload.get("cost", 0))
        return total
