"""Tests for checkpoints with rewind.

Turn-Level Checkpoint from the corpus (arXiv 2609.00006): snapshot
of the worktree at each checkpoint and restoration (rewind) on
failure or broken postcondition. Shadow-git: a hidden git repo
INSIDE the worktree that does not pollute the user's state.
"""
import subprocess as sp
from pathlib import Path

import pytest

from melian.core.checkpoints import ShadowCheckpointer


def init_worktree(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    sp.run(["git", "init", "-q"], cwd=path, check=True)
    (path / "base.txt").write_text("v1\n")
    sp.run(["git", "add", "-A"], cwd=path, check=True)
    sp.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
            "commit", "-qm", "init"], cwd=path, check=True)
    return path


class TestShadowCheckpointer:
    def test_basic_checkpoint_and_rewind(self, tmp_path: Path):
        """The pattern's flow: checkpoint → the agent breaks something
        → rewind restores exactly the checkpoint state."""
        wt = init_worktree(tmp_path / "wt")
        cp = ShadowCheckpointer(worktree=wt)

        c1 = cp.checkpoint(label="inicio")
        (wt / "base.txt").write_text("AGENTE LO ROMPIO\n")
        (wt / "nuevo.txt").write_text("basura\n")

        cp.rewind(c1)
        assert (wt / "base.txt").read_text() == "v1\n"
        assert not (wt / "nuevo.txt").exists()   # creado tras cp: fuera

    def test_the_shadow_does_not_contaminate_the_users_git(self, tmp_path: Path):
        """Pattern requirement: snapshots WITHOUT touching the history
        or the git state of the user's worktree."""
        wt = init_worktree(tmp_path / "wt")
        antes = sp.run(["git", "log", "--oneline"], cwd=wt,
                       capture_output=True, text=True).stdout
        status_antes = sp.run(["git", "status", "--porcelain"],
                               cwd=wt, capture_output=True,
                               text=True).stdout
        cp = ShadowCheckpointer(worktree=wt)
        c1 = cp.checkpoint(label="x")
        (wt / "base.txt").write_text("cambiado\n")
        cp.checkpoint(label="y")
        # the user's git: same commits, same status (dirty
        # from THEIR change, not from the shadow)
        despues = sp.run(["git", "log", "--oneline"], cwd=wt,
                         capture_output=True, text=True).stdout
        status_despues = sp.run(["git", "status", "--porcelain"],
                                cwd=wt, capture_output=True,
                                text=True).stdout
        assert antes == despues
        assert "base.txt" in status_despues
        assert ".shadow-checkpoints" not in status_despues

    def test_rewind_to_an_intermediate_checkpoint(self, tmp_path: Path):
        """Several checkpoints: rewind to the MIDDLE one, not the first."""
        wt = init_worktree(tmp_path / "wt")
        cp = ShadowCheckpointer(worktree=wt)
        cp.checkpoint(label="c1")
        (wt / "base.txt").write_text("v2\n")
        c2 = cp.checkpoint(label="c2")
        (wt / "base.txt").write_text("v3 MAL\n")
        cp.rewind(c2)
        assert (wt / "base.txt").read_text() == "v2\n"

    def test_checkpoints_are_listed(self, tmp_path: Path):
        wt = init_worktree(tmp_path / "wt")
        cp = ShadowCheckpointer(worktree=wt)
        cp.checkpoint(label="antes-del-agente")
        cps = cp.list_checkpoints()
        assert len(cps) == 1
        assert cps[0]["label"] == "antes-del-agente"

    def test_rewind_to_nonexistent_checkpoint_rejected(self, tmp_path: Path):
        wt = init_worktree(tmp_path / "wt")
        cp = ShadowCheckpointer(worktree=wt)
        with pytest.raises(ValueError):
            cp.rewind("no-existe")

    def test_the_rewind_leaves_a_verifiable_event(self, tmp_path: Path):
        """The restore is auditable: the method returns what it restored."""
        wt = init_worktree(tmp_path / "wt")
        cp = ShadowCheckpointer(worktree=wt)
        c1 = cp.checkpoint(label="seguro")
        (wt / "base.txt").write_text("roto\n")
        info = cp.rewind(c1)
        assert info["checkpoint"] == c1
        assert info["restored_files"] >= 1
        assert info["removed_files"] >= 0


class TestSymlinks:
    def test_the_users_symlink_is_respected(self, tmp_path: Path):
        """A symbolic link is respected as a LINK (not followed):
        it neither duplicates content nor creates cycles."""
        import os
        wt = init_worktree(tmp_path / "wt")
        # the user has a relative symlink
        try:
            os.symlink("base.txt", wt / "enlace.txt")
        except OSError as e:
            # Windows without Developer Mode / admin cannot create symlinks
            import pytest
            pytest.skip(f"symlinks not available on this system: {e}")
        cp = ShadowCheckpointer(worktree=wt)
        c1 = cp.checkpoint(label="con-symlink")
        # the agent breaks the link (points it elsewhere)
        (wt / "enlace.txt").unlink()
        os.symlink("/etc/passwd", wt / "enlace.txt")
        cp.rewind(c1)
        assert (wt / "enlace.txt").is_symlink()
        assert os.readlink(wt / "enlace.txt") == "base.txt"
