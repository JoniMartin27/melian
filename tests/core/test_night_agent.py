"""Tests for NightSprint delegating to an IAgentProvider.

The night can now delegate the real work to a CLI agent
(OpenCode): the agent works in the subcontract's WORKTREE, the
result is validated and one agent's failure does NOT bring down
the night.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from melian.adapters.agents.base import AgentRunResult, AgentTask, IAgentProvider
from melian.core.bus import restore_bus
from melian.core.night import NightSprint
from melian.core.signals import SignalInbox
from melian.core.smc import Contract, Effect, Postcondition, StateMachine


def init_repo(path: Path) -> Path:
    """Minimal git repo for real worktrees."""
    import subprocess as sp
    path.mkdir(parents=True, exist_ok=True)
    sp.run(["git", "init", "-q"], cwd=path, check=True)
    (path / "README.md").write_text("# repo\n")
    sp.run(["git", "add", "-A"], cwd=path, check=True)
    sp.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
            "commit", "-qm", "init"], cwd=path, check=True)
    return path


class RecordingAgent(IAgentProvider):
    """Fake agent: records the tasks it receives."""

    name = "recording"

    def __init__(self, results=None):
        self.tasks_seen = []
        self._results = results or []

    def run(self, task: AgentTask) -> AgentRunResult:
        self.tasks_seen.append(task)
        if self._results:
            r = self._results.pop(0)
            return r
        return AgentRunResult(ok=True, output="hecho", exit_code=0)

    def capabilities(self):
        from melian.adapters.agents.base import AgentCapabilities
        return AgentCapabilities()


def make_parent(tmp_path: Path, n_tasks: int = 2) -> Contract:
    return Contract(
        contract_id="C-NIGHT",
        purpose="sprint nocturno con delegacion en agente",
        scope_paths=("./src",),
        allowed_effects=(Effect.READ, Effect.WRITE),
        allowed_commands=("pytest",),
        forbidden_effects=(Effect.PUBLISH,),
        budget_effects=10 * n_tasks,
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=4)).isoformat(),
        postconditions=(Postcondition(id="p", description="ok",
                                      check_command="true"),),
    )


class TestDelegation:
    def test_agent_receives_the_sprint_tasks(self, tmp_path):
        """Each subcontract's work is delegated to the IAgentProvider."""
        repo = self._init_repo(tmp_path)
        agente = RecordingAgent()
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05,
            agent=agente)
        report = sprint.run(parent=make_parent(tmp_path),
                            tasks=("docstrings", "tests"))
        # one agent task for each sprint task
        assert len(agente.tasks_seen) == 2
        prompts = [t.prompt for t in agente.tasks_seen]
        assert "docstrings" in prompts[0] or "docstrings" in prompts[1]

    def test_agent_cwd_is_the_subcontract_worktree(self, tmp_path):
        """Governance: the agent works INSIDE the child's worktree,
        never in the main repo."""
        repo = self._init_repo(tmp_path)
        agente = RecordingAgent()
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05,
            agent=agente)
        sprint.run(parent=make_parent(tmp_path), tasks=("t1",))
        wt = agente.tasks_seen[0].cwd
        assert wt is not None
        assert str(tmp_path / "wts") in str(wt)
        assert Path(wt).exists()
        assert Path(wt) != repo

    def test_the_agent_timeout_is_finite(self, tmp_path):
        repo = self._init_repo(tmp_path)
        agente = RecordingAgent()
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05,
            agent=agente)
        sprint.run(parent=make_parent(tmp_path), tasks=("t1",))
        assert agente.tasks_seen[0].timeout_s > 0
        assert agente.tasks_seen[0].timeout_s <= 3600  # sanamente finito

    def test_agent_failure_does_not_take_down_the_night(self, tmp_path):
        """Isolation: task 1's agent blows up; task 2 still runs
        and the report reflects it."""
        repo = self._init_repo(tmp_path)
        agente = RecordingAgent(results=[
            AgentRunResult(ok=False, output="boom agente", exit_code=1),
            AgentRunResult(ok=True, output="bien", exit_code=0),
        ])
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05,
            agent=agente)
        report = sprint.run(parent=make_parent(tmp_path),
                            tasks=("explota", "sigue"))
        estados = {t.name: t.status for t in report.tasks}
        assert estados["explota"] == "failed"
        assert estados["sigue"] == "completed"
        assert "boom agente" in report.tasks[0].detail

    def test_the_delegated_work_leaves_events_on_the_bus(self, tmp_path):
        """The Watchtower has to SEE the agent's work: each
        delegation emits agent.started/agent.completed on the
        subcontract's bus."""
        repo = self._init_repo(tmp_path)
        agente = RecordingAgent()
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05,
            agent=agente)
        sprint.run(parent=make_parent(tmp_path), tasks=("t1",))
        bus = restore_bus(tmp_path / "bus.jsonl")
        tipos = [e.type_ for e in bus._history]
        assert "agent.started" in tipos
        assert "agent.completed" in tipos

    def test_without_an_agent_the_sprint_still_works(self, tmp_path):
        """Compatibility: without an agent, the sprint uses the pipeline
        as before (the tests in test_night.py remain the proof)."""
        repo = self._init_repo(tmp_path)
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05)
        report = sprint.run(parent=make_parent(tmp_path), tasks=("t1",))
        assert report.tasks[0].status == "completed"

    # -- helpers ---------------------------------------------------------
    def _init_repo(self, tmp_path: Path) -> Path:
        return init_repo(tmp_path / "repo")


class TestWorktreeSlug:
    def test_task_with_spaces_and_accents_produces_a_valid_name(self, tmp_path):
        """Real E2E bug (): the task text as a branch
        name breaks git. The slug makes it safe."""
        from melian.core.night import _slug
        s = _slug("añade un comentario al inicio de app.py que diga E2E-OK")
        assert " " not in s
        assert "ñ" not in s
        assert s.startswith("anade-un-comentario-al-inicio-de-app-py")
        assert len(s) <= 40

    def test_long_task_is_bounded(self):
        from melian.core.night import _slug
        assert len(_slug("x" * 200)) <= 40

    def test_irreducible_task_is_not_empty(self):
        from melian.core.night import _slug
        assert _slug("???!!!") == "task"

    def test_the_sprint_with_a_phrase_task_works_e2e(self, tmp_path):
        """The task as a full natural-language sentence, real worktrees."""
        repo = init_repo(tmp_path / "repo")
        agente = RecordingAgent()
        sprint = NightSprint(
            repo_path=repo, bus_path=tmp_path / "bus.jsonl",
            inbox=SignalInbox(tmp_path / "inbox.jsonl"),
            worktree_root=tmp_path / "wts", interval_s=0.05,
            agent=agente)
        report = sprint.run(
            parent=make_parent(tmp_path),
            tasks=("añade un comentario al inicio de app.py que diga E2E-OK",))
        assert report.tasks[0].status == "completed"
        assert Path(report.tasks[0].worktree).exists()
