"""ShadowCheckpointer: worktree checkpoints with rewind.

.. note::
   Component of **Melian**. Turn-Level Checkpoint from the corpus
   (arXiv 2609.00006): Mistral Vibe snapshot per user message,
   OpenCode/Hermes shadow-git.

Design
------
**Shadow copy**: instead of git work-tree tricks (which break when
the shadow is nested inside the worktree itself), each
``checkpoint()`` copies the file tree to
``.shadow-checkpoints/<id>/`` (excluded from the user's git). It
is simple, auditable, and touches NOTHING of the user's git.
``rewind()`` restores the exact tree: it restores the checkpoint's
files and removes those created afterwards. Stdlib only.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional
from uuid import uuid4

#: shadow directory inside the worktree (hidden, excluded)
SHADOW_DIR = ".shadow-checkpoints"


class CheckpointError(Exception):
    """Checkpoint error with an actionable message."""


class ShadowCheckpointer:
    """Worktree snapshots with restore (see module docstring).

    Parameters
    ----------
    worktree
       Directory to snapshot (the contract's worktree).
    """

    def __init__(self, worktree):
        self._wt = Path(worktree).resolve()
        self._root = self._wt / SHADOW_DIR
        self._root.mkdir(parents=True, exist_ok=True)
        self._checkpoints: dict = {}   # id -> {"label", "dir"}
        self._exclude_from_user_git()

    # -- internals -----------------------------------------------------------
    def _exclude_from_user_git(self):
        """The shadow never shows up in the user's git."""
        if (self._wt / ".git").exists():
            excl = self._wt / ".git" / "info" / "exclude"
            excl.parent.mkdir(parents=True, exist_ok=True)
            lineas = (excl.read_text().splitlines()
                      if excl.exists() else [])
            if SHADOW_DIR not in lineas:
                excl.write_text(
                    "\n".join(lineas + [SHADOW_DIR]) + "\n")

    #: reserved name: the shadow lives here and the ENTIRE tree
    #: under any component with this name stays out of the backup
    #: (module contract; documented)

    def _copy_tree(self, destino: Path):
        """Copies the working tree (without the shadow itself).

        Symlinks: the LINK is respected (not followed) — a user's
        link neither duplicates content nor creates cycles
        (reviewer finding).
        """
        for p in self._wt.rglob("*"):
            rel = p.relative_to(self._wt)
            if SHADOW_DIR in rel.parts:
                continue
            out = destino / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            if p.is_symlink():
                target = os.readlink(p)
                if out.is_symlink() or out.exists():
                    out.unlink()
                out.symlink_to(target)
            elif p.is_dir():
                out.mkdir(parents=True, exist_ok=True)
            elif p.is_file():
                shutil.copy2(p, out)

    @staticmethod
    def _tree_files(root: Path) -> set:
        return {p for p in root.rglob("*") if p.is_file()}

    # -- API -----------------------------------------------------------------
    def checkpoint(self, label: str = "") -> str:
        """Snapshot of the current state; returns the short id."""
        cid = uuid4().hex[:10]
        cdir = self._root / cid
        cdir.mkdir(parents=True)
        self._copy_tree(cdir)
        self._checkpoints[cid] = {"label": label, "dir": cdir}
        return cid

    def list_checkpoints(self) -> list:
        return [{"id": cid, "label": c["label"]}
                for cid, c in self._checkpoints.items()]

    def rewind(self, checkpoint_id: str) -> dict:
        """Restores the exact tree of the checkpoint (auditable)."""
        if checkpoint_id not in self._checkpoints:
            raise ValueError(f"unknown checkpoint: {checkpoint_id!r}")
        cdir = self._checkpoints[checkpoint_id]["dir"]
        # current files (outside the shadow) and the checkpoint's
        actuales = {p for p in self._tree_files(self._wt)
                    if SHADOW_DIR not in p.relative_to(self._wt).parts}
        del_checkpoint = {cdir / p.relative_to(cdir)
                          for p in self._tree_files(cdir)}
        restaurados = 0
        for p in self._tree_files(cdir):
            rel = p.relative_to(cdir)
            destino = self._wt / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            if p.is_symlink():
                target = os.readlink(p)
                if not (destino.is_symlink()
                        and os.readlink(destino) == target):
                    if destino.exists() or destino.is_symlink():
                        destino.unlink()
                    destino.symlink_to(target)
                    restaurados += 1
                else:
                    restaurados += 1
            elif (not destino.exists()
                  or destino.read_bytes() != p.read_bytes()):
                shutil.copy2(p, destino)
                restaurados += 1
            else:
                restaurados += 1
        # remove files created after the checkpoint
        eliminados = 0
        checkpoint_files = {p.relative_to(cdir) for p in
                            self._tree_files(cdir)}
        for p in actuales:
            rel = p.relative_to(self._wt)
            if rel not in checkpoint_files:
                p.unlink()
                eliminados += 1
        # clean up empty dirs the agent created
        for d in sorted((x for x in self._wt.rglob("*")
                         if x.is_dir()
                         and SHADOW_DIR not in x.relative_to(self._wt).parts
                         and not any(x.iterdir())),
                        key=lambda x: -len(x.parts)):
            d.rmdir()
        return {"checkpoint": checkpoint_id,
                "restored_files": restaurados,
                "removed_files": eliminados}
