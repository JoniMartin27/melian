"""Tests for real git worktrees  ().

Each fan-out subtask works isolated in its own physical worktree:
two agents in parallel never step on each other.
"""
import subprocess
from pathlib import Path

import pytest

from melian.core.worktrees import WorktreeManager, WorktreeError


def init_repo(path: Path) -> Path:
    """Creates a minimal git repo with one committed file."""
    path.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(
        ["git", *a], cwd=path, capture_output=True, check=True)
    run("init", "-q")
    run("config", "user.email", "t@t")
    run("config", "user.name", "t")
    (path / "base.txt").write_text("contenido base")
    run("add", "-A")
    run("commit", "-q", "-m", "init")
    return path


class TestWorktreeManager:
    def test_creates_worktree_with_repo_content(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        wm = WorktreeManager(repo)
        wt = wm.create("tarea-a")
        assert (wt / "base.txt").exists()
        assert (wt / ".git").exists()  # it is a real git checkout

    def test_worktrees_are_isolated(self, tmp_path):
        """two tasks in parallel do not see each other's files."""
        repo = init_repo(tmp_path / "repo")
        wm = WorktreeManager(repo)
        wt_a = wm.create("tarea-a")
        wt_b = wm.create("tarea-b")
        # agent A writes in its worktree
        (wt_a / "cambio-de-a.txt").write_text("trabajo de A")
        # B does NOT see A's change...
        assert not (wt_b / "cambio-de-a.txt").exists()
        # ...nor does the main repo
        assert not (repo / "cambio-de-a.txt").exists()
        # and vice versa
        (wt_b / "cambio-de-b.txt").write_text("trabajo de B")
        assert not (wt_a / "cambio-de-b.txt").exists()

    def test_list_and_remove(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        wm = WorktreeManager(repo)
        wt = wm.create("tarea-x")
        assert "tarea-x" in wm.list()
        wm.remove("tarea-x")
        assert "tarea-x" not in wm.list()
        assert not wt.exists()

    def test_removing_what_does_not_exist_is_a_clear_error(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        wm = WorktreeManager(repo)
        with pytest.raises(WorktreeError, match="does not exist"):
            wm.remove("fantasma")

    def test_remove_with_unharvested_work_fails_closed(self, tmp_path):
        """Reviewer finding: without force, uncommitted work is NOT
        lost — git fails and the error says to harvest first."""
        repo = init_repo(tmp_path / "repo")
        wm = WorktreeManager(repo)
        wt = wm.create("con-trabajo")
        (wt / "sin-commitear.txt").write_text("trabajo valioso")
        with pytest.raises(WorktreeError, match="unharvested"):
            wm.remove("con-trabajo")
        # the file is still there: nothing was lost
        assert (wt / "sin-commitear.txt").exists()

    def test_remove_with_force_discards_deliberately(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        wm = WorktreeManager(repo)
        wt = wm.create("descartable")
        (wt / "x.txt").write_text("x")
        wm.remove("descartable", force=True)
        assert not wt.exists()

    def test_the_repository_must_be_git(self, tmp_path):
        no_repo = tmp_path / "plano"
        no_repo.mkdir()
        with pytest.raises(WorktreeError, match="git"):
            WorktreeManager(no_repo)


class TestFanOutWithWorktrees:
    def test_fanout_creates_one_worktree_per_child(self, tmp_path):
        from datetime import datetime, timedelta, timezone

        from melian.adapters.providers.stub import StubProvider
        from melian.adapters.pipeline import ProviderPipeline
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor
        from melian.core.smc import Contract, Effect, Postcondition

        repo = init_repo(tmp_path / "repo")
        parent = Contract(
            contract_id="C-P",
            purpose="padre del fan-out",
            scope_paths=(str(repo),),
            allowed_effects=(Effect.READ, Effect.WRITE),
            allowed_commands=("git",),
            forbidden_effects=(Effect.NET,),
            budget_effects=30,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
        )
        ex = ContractExecutor(
            pipeline=ProviderPipeline(StubProvider()), bus=EventBus())
        hijos = ex.fan_out(
            parent, tasks=("docstrings", "tests", "readme"),
            worktree_root=str(tmp_path / "wt"),
        )
        assert len(hijos) == 3
        # one registered worktree per task
        assert set(ex.worktrees["C-P"]) == {"docstrings", "tests", "readme"}
        for task, wt_path in ex.worktrees["C-P"].items():
            assert Path(wt_path).exists()
            assert (Path(wt_path) / "base.txt").exists()

    def test_fanout_without_worktree_root_creates_nothing(self, tmp_path):
        from datetime import datetime, timedelta, timezone

        from melian.adapters.providers.stub import StubProvider
        from melian.adapters.pipeline import ProviderPipeline
        from melian.core.bus import EventBus
        from melian.core.executor import ContractExecutor
        from melian.core.smc import Contract, Effect, Postcondition

        parent = Contract(
            contract_id="C-P2", purpose="p", scope_paths=("./x",),
            allowed_effects=(Effect.READ,), allowed_commands=("true",),
            forbidden_effects=(Effect.NET,), budget_effects=10,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            postconditions=(Postcondition(id="p", description="ok", check_command="true"),),
        )
        ex = ContractExecutor(
            pipeline=ProviderPipeline(StubProvider()), bus=EventBus())
        hijos = ex.fan_out(parent, tasks=("a", "b"))
        assert len(hijos) == 2
        assert not ex.worktrees  # sin worktree_root: sin worktrees
