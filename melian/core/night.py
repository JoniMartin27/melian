"""NightSprint: the real night sprint.

.. note::
   Component of **Melian** (open source standard). Brings
   all the pieces together in the composition that gives the project
   its name: contracts + fan-out with real worktrees + a daemon
   observing in parallel + asynchronous human signals + morning
   report.

What it does, in one sentence
-----------------------------
Takes a parent contract and a list of tasks, starts the Watchtower
daemon, distributes the tasks into subcontracts with one physical
worktree each, executes each subcontract with governed actions while draining signals from the inbox, and at
daybreak delivers a per-task report with the observer's findings.

Typical use
----------
>>> sprint = NightSprint(repo_path=repo, bus_path=".melian/bus.jsonl",
...                      inbox=SignalInbox(".melian/inbox.jsonl"))
>>> report = sprint.run(parent=contract, tasks=("docstrings", "tests"),
...                     steps_per_task=4)
>>> print(report.morning_report())   # the report the human reads

Design
------
- **Daemon in parallel**: during the WHOLE sprint, the Watchtower
  scans the persisted bus; drift in any contract (including one
  outside the sprint) is stopped without taking down the night.
- **One task = one subcontract = one worktree** the
  inherited budget never exceeds the parent's.
- **Governed work**: every step of every task is a GovernedRunner
  action on the bus — the Watchtower sees the real work.
- **Delegation to agents**: given an IAgentProvider, each
  subcontract's work is delegated to the CLI agent (e.g.
  OpenCode) INSIDE the child's worktree — file sandbox,
  finite timeout, agent.started/completed events on the bus, and
  an agent failure is isolated (does not take down the night).
- **Morning report**: readable plain text : tasks,
  status, observer findings and applied signals.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .bus import EventBus, persist_bus, restore_bus
from .runner import GovernedRunner
from .signals import SignalInbox
from .taint import mark_untrusted
from ..adapters.base import ModelRequest
from .smc import Contract, StateMachine
from .worktrees import WorktreeManager
from ..adapters.pipeline import ProviderPipeline
from ..adapters.providers.stub import StubProvider
from ..observers.daemon import WatchtowerDaemon
from ..observers.watchtower import Watchtower


def _slug(texto: str, max_len: int = 40) -> str:
    """Safe slug for worktree/git branch names.

    The task text is natural language (spaces, accents,
    punctuation); git does not accept those in branch names. ASCII,
    no spaces, bounded length.
    """
    import re as _re
    import unicodedata as _ud
    norma = _ud.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    norma = _re.sub(r"[^a-zA-Z0-9]+", "-", norma).strip("-").lower()
    return (norma or "task")[:max_len]


@dataclass
class TaskReport:
    """Status of a sprint task for the morning report."""
    name: str
    contract_id: str
    worktree: str
    status: str          # completed | failed
    detail: str = ""


@dataclass
class NightReport:
    """The report the human reads in the morning."""
    parent_id: str
    tasks: list = field(default_factory=list)
    findings: list = field(default_factory=list)      # daemon findings
    signals_applied: list = field(default_factory=list)

    def morning_report(self) -> str:
        """Morning report in plain text, readable without tools."""
        ok = sum(1 for t in self.tasks if t.status == "completed")
        lineas = [f"Night sprint '{self.parent_id}': completed: {ok}/{len(self.tasks)}"]
        for t in self.tasks:
            lineas.append(f"  - {t.name} [{t.status}] worktree: {t.worktree}")
        if self.signals_applied:
            lineas.append(f"Human signals applied: {len(self.signals_applied)}")
            for s in self.signals_applied:
                lineas.append(f"  - {s}")
        if self.findings:
            lineas.append(f"Observer findings: {len(self.findings)}")
            for f in self.findings:
                kind = f.payload.get("kind", f.type_)
                detail = f.payload.get("detail", "")
                lineas.append(f"  - [{kind}] {f.contract_id}: {detail}")
        else:
            lineas.append("Observer: no drift (quiet night)")
        return "\n".join(lineas)


class NightSprint:
    """Orchestrator of the night sprint (see module docstring)."""

    def __init__(self, repo_path, bus_path, inbox: SignalInbox,
                 worktree_root: str, interval_s: float = 30.0,
                 pipeline: Optional[ProviderPipeline] = None,
                 agent=None, agent_timeout_s: float = 600.0):
        from ..adapters.agents.base import IAgentProvider
        self._repo = Path(repo_path)
        self._bus_path = Path(bus_path)
        self._inbox = inbox
        self._worktree_root = worktree_root
        self._interval_s = interval_s
        self._pipeline = pipeline or ProviderPipeline(StubProvider())
        #: optional IAgentProvider: with an agent, each
        #: subcontract's work is DELEGATED (the agent works in the
        #: child's worktree); without one, pipeline as usual.
        if agent is not None and not isinstance(agent, IAgentProvider):
            raise TypeError("agent must be an IAgentProvider")
        self._agent = agent
        self._agent_timeout_s = agent_timeout_s

    def _run_delegated(self, bus, runner, task, child_id, wt_path):
        """Delegates the task to the CLI agent, governed.

        The agent receives the subcontract's worktree as cwd (its
        file sandbox), a finite timeout and the task prompt. The
        agent's exit decides the child's completed/failed status;
        the Watchtower sees agent.started/completed on the bus.
        """
        from ..adapters.agents.base import AgentTask
        bus.emit("agent.started", contract_id=child_id,
                 agent_id="night-sprint",
                 payload={"task": task, "worktree": str(wt_path),
                          "agent": getattr(self._agent, "name", "agent")})
        resultado = self._agent.run(AgentTask(
            prompt=(f"Work on this task in this repository: {task}. "
                    f"Contract {child_id}."),
            cwd=str(wt_path),
            timeout_s=self._agent_timeout_s,
        ))
        # the agent's exit decides: ok=False is a child failure
        # (visible in the morning report, isolated from the rest)
        if not resultado.ok:
            bus.emit("agent.failed", contract_id=child_id,
                     agent_id="night-sprint",
                     payload={"task": task, "exit_code": resultado.exit_code,
                              "detail": mark_untrusted(
                                  resultado.output[:200])})
            raise RuntimeError(
                f"agent failed (exit {resultado.exit_code}): "
                f"{resultado.output[:200]}")
        bus.emit("agent.completed", contract_id=child_id,
                 agent_id="night-sprint",
                 payload={"task": task, "exit_code": resultado.exit_code,
                          # foreign output: fenced — text we
                          # never wrote travels unmarked
                          "output": mark_untrusted(resultado.output)})
        runner.action(
            f"agent-delegate-{task}",
            lambda: resultado.output,
            contract_id=child_id,
            context={"task": task, "delegated": True,
                     "worktree": str(wt_path),
                     "exit_code": resultado.exit_code},
        )

    def run(self, parent: Contract, tasks: tuple,
            steps_per_task: int = 3) -> NightReport:
        """Runs the full sprint and returns the report."""
        bus = restore_bus(self._bus_path)
        bus.emit("night.started", contract_id=parent.contract_id,
                 agent_id="night-sprint",
                 payload={"tasks": list(tasks)})

        # the observer watches over the whole night, in parallel
        daemon = WatchtowerDaemon(bus_path=self._bus_path,
                                  interval_s=self._interval_s)
        daemon.start()

        smc = StateMachine()
        signals_applied: list = []
        report = NightReport(parent_id=parent.contract_id)

        try:
            # fan-out: one subcontract + worktree per task 
            wt_manager = WorktreeManager(self._repo, root=self._worktree_root)
            per_child = max(1, parent.budget_effects // max(1, len(tasks)))
            for i, task in enumerate(tasks, start=1):
                child_id = f"{parent.contract_id}.{i}"
                child = parent.amend(
                    approved_by="night-sprint",
                    reason=f"sprint task {task}",
                    contract_id=child_id,
                    parent_id=parent.contract_id,
                    budget_effects=per_child,
                    purpose=f"{task} (night sprint)",
                )
                activo = smc.approve(child)
                wt_path = wt_manager.create(
                    f"{parent.contract_id}-{i}-{_slug(task)}")

                # sprint contract's signals: drained at the start of
                # each task (this contract's) via the inbox
                for sig in self._inbox.drain(parent.contract_id):
                    signals_applied.append(sig.body)
                    bus.emit("human.signal.applied",
                             contract_id=parent.contract_id,
                             agent_id="night-sprint",
                             payload={"signal_id": sig.signal_id, **sig.body})

                # the task runs as governed actions
                # — or DELEGATED to the CLI agent —
                runner = GovernedRunner(bus=bus)
                final_state = "completed"
                failure = ""
                try:
                    if self._agent is not None:
                        self._run_delegated(
                            bus=bus, runner=runner, task=task,
                            child_id=child_id, wt_path=wt_path)
                    else:
                        for step in range(1, steps_per_task + 1):
                            runner.action(
                                f"night-step-{step}",
                                lambda s=step: self._pipeline.complete(
                                    ModelRequest(
                                        prompt=f"{task}: step {s}",
                                        metadata={"contract_id": child_id},
                                    )
                                ).text,
                                contract_id=child_id,
                                context={"task": task, "step": step},
                            )
                    activo = smc.complete(activo)
                except Exception as e:
                    final_state = "failed"
                    failure = str(e)[:200]
                    activo = smc.fail(activo, reason=failure)

                report.tasks.append(TaskReport(
                    name=task, contract_id=child_id,
                    worktree=str(wt_path), status=final_state,
                    detail=failure,
                ))
                # persist progress: the daemon only sees the disk;
                # without this, the sprint's work would be invisible
                persist_bus(bus, self._bus_path)
        finally:
            # the report collects findings ALREADY acted on by the daemon
            time.sleep(self._interval_s * 2)  # let the observer breathe
            daemon.stop()

        # final findings from the bus (those the daemon published)
        bus_final = restore_bus(self._bus_path)
    # findings the daemon stopped during the night
        findings: list = []
        seen = set()
        for e in bus_final._history:
            if e.type_.startswith("watchtower.") and e.contract_id not in seen:
                findings.append(e)
                seen.add(e.contract_id)
        report.findings = findings
        report.signals_applied = signals_applied

        bus_final.emit("night.completed", contract_id=parent.contract_id,
                       agent_id="night-sprint",
                       payload={"tasks": len(report.tasks),
                                "completed": sum(1 for t in report.tasks
                                                 if t.status == "completed")})
        persist_bus(bus_final, self._bus_path)
        return report
