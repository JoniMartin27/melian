"""Tests for the night sprint .

Real E2E: temporary git repos, physical worktrees, a daemon in
parallel, inbox signals, injected drift detected and a morning
report per task.
"""
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.providers.stub import StubProvider
from melian.core.bus import EventBus, persist_bus, restore_bus
from melian.core.night import NightSprint
from melian.core.signals import SignalInbox
from melian.core.smc import Contract, Effect, Postcondition, StateMachine


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=path,
                                    capture_output=True, check=True)
    run("init", "-q")
    run("config", "user.email", "t@t")
    run("config", "user.name", "t")
    (path / "base.txt").write_text("base")
    run("add", "-A")
    run("commit", "-q", "-m", "init")
    return path


def make_parent(repo: Path) -> Contract:
    return Contract(
        contract_id="C-NIGHT",
        purpose="sprint nocturno de prueba",
        scope_paths=(str(repo),),
        allowed_effects=(Effect.READ, Effect.WRITE, Effect.EXECUTE, Effect.GIT_LOCAL),
        allowed_commands=("git",),
        forbidden_effects=(Effect.NET,),
        budget_effects=90,
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
    )


class TestNightSprint:
    def test_night_sprint_e2e(self, tmp_path: Path):
        """Full cycle: 3 tasks in real worktrees, instrumented
        execution, a report per task, and everything on the bus."""
        repo = init_repo(tmp_path / "repo")
        bus_path = tmp_path / "bus.jsonl"
        inbox = SignalInbox(tmp_path / "inbox.jsonl")

        sprint = NightSprint(
            repo_path=repo,
            bus_path=bus_path,
            inbox=inbox,
            worktree_root=str(tmp_path / "wts"),
            interval_s=0.02,
        )
        report = sprint.run(parent=make_parent(repo), tasks=(
            "docstrings-modulo-a",
            "tests-modulo-b",
            "readme-ejemplos",
        ), steps_per_task=2)

        # 3 tasks completed with their own worktree
        assert len(report.tasks) == 3
        assert all(t.status == "completed" for t in report.tasks)
        for t in report.tasks:
            assert Path(t.worktree).exists()
            assert (Path(t.worktree) / "base.txt").exists()

        # the work was left audited on the persisted bus
        bus = restore_bus(bus_path)
        tipos = [e.type_ for e in bus.history_for("C-NIGHT")]
        assert "night.started" in tipos
        # governed work: actions carry the
        # contract_id of each CHILD (C-NIGHT.1, ...)
        todos = [e.type_ for e in bus._history]
        assert "action.completed" in todos
        assert "night.completed" in tipos

        # morning report: per task, with a readable summary
        texto = report.morning_report()
        assert "docstrings-modulo-a" in texto
        assert "completed: 3" in texto

    def test_the_daemon_detects_drift_during_the_sprint(self, tmp_path: Path):
        """Drift injected midway through the sprint -> the daemon acts
        and the report reflects it."""
        repo = init_repo(tmp_path / "repo")
        bus_path = tmp_path / "bus.jsonl"

        # pre-inject a loop in ANOTHER contract's bus: the daemon
        # must brake it while the sprint runs
        bus = EventBus()
        for _ in range(12):
            bus.emit("step.attempted", contract_id="C-ROTA", agent_id="ag-9",
                     payload={"action": "reintentar"})
        persist_bus(bus, bus_path)

        sprint = NightSprint(
            repo_path=repo, bus_path=bus_path,
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=str(tmp_path / "wts"), interval_s=0.02,
        )
        report = sprint.run(parent=make_parent(repo),
                            tasks=("tarea-sana",), steps_per_task=1)

        # the healthy task completed despite the broken contract being braked
        assert report.tasks[0].status == "completed"
        # the daemon braked the broken contract and it stayed on the bus
        bus2 = restore_bus(bus_path)
        tipos_rotos = [e.type_ for e in bus2.history_for("C-ROTA")]
        assert "watchtower.halt" in tipos_rotos
        # and the morning report reports it
        assert "C-ROTA" in report.morning_report()

    def test_the_midnight_signal_is_applied(self, tmp_path: Path):
        """The human leaves a signal during the sprint; the executor
        applies it at its checkpoint without stopping the night ."""
        repo = init_repo(tmp_path / "repo")
        bus_path = tmp_path / "bus.jsonl"
        inbox = SignalInbox(tmp_path / "inbox.jsonl")

        # the signal arrives BEFORE the sprint starts (asynchrony)
        inbox.leave(contract_id="C-NIGHT", body={"orden": "prioriza el readme"},
                    sender="telegram-humano")

        sprint = NightSprint(repo_path=repo, bus_path=bus_path,
                            inbox=inbox,
                            worktree_root=str(tmp_path / "wts"),
                            interval_s=0.02)
        report = sprint.run(parent=make_parent(repo), tasks=("t1",), steps_per_task=2)
        assert report.signals_applied == [{"orden": "prioriza el readme"}]
        assert report.tasks[0].status == "completed"
