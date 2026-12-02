"""WorktreeManager  ().

Each fan-out subtask works isolated in its own physical git
worktree: two agents running in parallel never stomp on each
other's files. Uses git via subprocess — no
dependencies.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional


class WorktreeError(Exception):
    """Actionable worktree error: the message says what to do."""


class WorktreeManager:
    """Manages named git worktrees under a root.

    Each `create(name)` produces an independent checkout of the
    repo at `<root>/<name>`; changes written there are invisible
    to the main repo and to the other worktrees.
    """

    def __init__(self, repo_path, root: Optional[str] = None):
        self._repo = Path(repo_path)
        if not (self._repo / ".git").exists():
            raise WorktreeError(
                f"{self._repo} is not a git repository (.git missing); "
                f"initialize it before creating worktrees"
            )
        self._root = Path(root) if root else self._repo.parent / "worktrees"
        self._root.mkdir(parents=True, exist_ok=True)

    def _git(self, *args) -> str:
        r = subprocess.run(
            ["git", *args], cwd=self._repo, capture_output=True, text=True)
        if r.returncode != 0:
            raise WorktreeError(
                f"git {' '.join(args)} failed: {r.stderr.strip()[:200]}"
            )
        return r.stdout

    def create(self, name: str) -> Path:
        """Creates (or reuses) the worktree `name` on branch wt/<name>."""
        target = self._root / name
        if target.exists():
            return target  # idempotent: reuse the existing one
        branch = f"wt/{name}"
        self._git("worktree", "add", "-b", branch, str(target))
        return target

    def list(self) -> list[str]:
        out = self._git("worktree", "list", "--porcelain")
        names = []
        for line in out.splitlines():
            if line.startswith("worktree "):
                path = Path(line.split(" ", 1)[1])
                if path.parent == self._root and path != self._repo:
                    names.append(path.name)
        return sorted(names)

    def remove(self, name: str, force: bool = False) -> None:
        """Removes the worktree `name`.

        Reviewer finding (): by default WITHOUT --force — if
        there are uncommitted changes, git fails and the work is
        not lost (fail-closed). `force=True` only when the caller
        decides to discard. After removal, `prune` cleans up the
        orphaned metadata.
        """
        if name not in self.list():
            raise WorktreeError(
                f"worktree '{name}' does not exist; available: {self.list()}"
            )
        args = ["worktree", "remove"]
        if force:
            args.append("--force")
        args.append(str(self._root / name))
        r = subprocess.run(["git", *args], cwd=self._repo,
                           capture_output=True, text=True)
        if r.returncode != 0 and not force:
            raise WorktreeError(
                f"worktree '{name}' has unharvested changes (commit "
                f"or copy the artifacts first): {r.stderr.strip()[:150]}. "
                f"Use force=True only to deliberately discard"
            )
        # clean up metadata of already-removed worktrees
        subprocess.run(["git", "worktree", "prune"], cwd=self._repo,
                       capture_output=True, text=True)
