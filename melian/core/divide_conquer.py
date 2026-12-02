"""DivideConquer: first-class divide and conquer.

.. note::
   Component of **Melian**. The principle: a large
   task is recursively DECOMPOSED into sub-branches, each
   sub-branch runs as a subtask with its budget from the tree, and
   the results are MERGED. It is the only way to scale agentic
   work without cost and drift growing linearly.

Pluggable pieces
-----------------------
- ``planner``: decides WHETHER a task is divided and into which
  sub-branches. Business rule, heuristic, or LLM (see
  ``examples/demo_divide_conquer.py``) — the harness imposes nothing.
- ``worker``: executes a leaf. Code, a model pipeline, or a
  CLI agent via ``IAgentProvider``.
- ``merger``: merges the results of the child branches. It receives
  :class:`BranchResult` (including the failed ones, marked) and
  decides — typically: healthy ones are combined, failed ones are
  counted.

Tree governance
--------------------
- **Budget distributed per level** and never exceeded: the root
  distributes among its daughters, and so on down to the leaves.
- **Fail-closed on min_budget**: if splitting would leave branches
  with less than the minimum, it does NOT split (a fat leaf >
  dead branches).
- **Bounded depth** (``max_depth``): recursion cut off.
- **Isolated branch failures**: a dead branch does not take down the
  tree; it reaches the merger as BranchResult(ok=False) and the
  merge decides.
- **Total auditability**: ``dc.divided`` / ``dc.conquered`` /
  ``dc.merged`` / ``dc.branch_failed`` on the bus, with branch ids
  that reflect the path (``C-RAIZ.1.2`` = second sub-branch of the
  root's first branch).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .bus import EventBus


@dataclass(frozen=True)
class Task:
    """A task in the divide-and-conquer tree.

    ``branch_id`` is assigned by the engine (path from the root);
    ``budget`` is its share of the budget.
    """

    purpose: str
    branch_id: str = ""
    budget: int = 0


@dataclass(frozen=True)
class BranchResult:
    """Result of a branch (leaf or merged subtree)."""

    branch_id: str
    ok: bool
    value: Optional[object] = None
    detail: str = ""


@dataclass(frozen=True)
class DivideConquerConfig:
    """Tree policy (declared by the contract)."""

    #: maximum division depth (1 = only daughters of the root)
    max_depth: int = 2
    #: minimum budget per branch: splitting below this is death
    min_budget: int = 10


#: planner: task -> [] (atomic) | [subtasks]
Planner = Callable[[Task], list]

#: worker: leaf task -> value
Worker = Callable[[Task], object]

#: merger: results of the daughters (ok and failed) -> merged value
Merger = Callable[[list], object]


class DivideConquer:
    """Divide-and-conquer engine (see module docstring).

    Parameters
    ----------
    planner, worker, merger
       The three pluggable pieces. ``merger`` may be None
       (atomic tasks or single-branch trees).
    bus
       dc.* audit trail of the whole tree.
    config
       Depth and minimum-budget policy.
    """

    def __init__(self, planner: Planner, worker: Worker,
                 merger: Optional[Merger], bus: EventBus,
                 config: Optional[DivideConquerConfig] = None):
        self._planner = planner
        self._worker = worker
        self._merger = merger
        self._bus = bus
        self._cfg = config or DivideConquerConfig()

    # -- API ----------------------------------------------------------------
    def solve(self, task: Task, budget: int,
              root_id: str = "C-ROOT") -> BranchResult:
        """Solves the task (possibly by dividing it)."""
        return self._solve(task, budget=budget, depth=0,
                           branch_id=root_id)

    # -- core --------------------------------------------------------------
    def _solve(self, task: Task, budget: int, depth: int,
               branch_id: str) -> BranchResult:
        subtasks = self._planificar(task, budget, depth, branch_id)
        if not subtasks:
            return self._conquer(task, branch_id)

        # distribute budget among the sub-branches
        por_rama = budget // len(subtasks)
        resultados = []
        for i, sub in enumerate(subtasks, start=1):
            sub_id = f"{branch_id}.{i}"
            sub = Task(purpose=sub.purpose, branch_id=sub_id,
                       budget=por_rama)
            resultados.append(
                self._solve(sub, budget=por_rama,
                            depth=depth + 1, branch_id=sub_id))

        if self._merger is None:
            # no merger: the tree only had to distribute; the
            # value is the list of leaf results
            sanas = [r.value for r in resultados if r.ok]
            return BranchResult(
                branch_id=branch_id, ok=bool(sanas), value=sanas or None,
                detail="" if sanas else "all branches failed")
        try:
            fusion = self._merger(resultados)
            self._bus.emit("dc.merged", contract_id=branch_id,
                           agent_id="divide-conquer",
                           payload={"branches": len(resultados),
                                    "failed": sum(1 for r in resultados
                                                  if not r.ok)})
            return BranchResult(branch_id=branch_id, ok=True,
                                value=fusion)
        except Exception as e:  # noqa: BLE001
            return BranchResult(branch_id=branch_id, ok=False,
                                detail=f"merger failed: {e}"[:200])

    def _planificar(self, task: Task, budget: int, depth: int,
                    branch_id: str) -> list:
        """Divides IF: there is depth, spare budget, and the
        planner says it divides."""
        if depth >= self._cfg.max_depth:
            return []   # depth exhausted: forced leaf
        try:
            subtasks = self._planner(task)
        except Exception as e:  # noqa: BLE001 — broken planner
            self._bus.emit("dc.branch_failed", contract_id=branch_id,
                           agent_id="divide-conquer",
                           payload={"detail": f"planner: {e}"[:200]})
            return []
        if not subtasks:
            return []   # atomic
        por_rama = budget // max(1, len(subtasks))
        if por_rama < self._cfg.min_budget:
            # fail-closed: do not split the budget into dead pieces
            self._bus.emit(
                "dc.divided", contract_id=branch_id,
                agent_id="divide-conquer",
                payload={"planned": len(subtasks),
                         "divided": False,
                         "reason": f"budget ({por_rama}) < "
                                   f"min ({self._cfg.min_budget})"})
            return []
        self._bus.emit("dc.divided", contract_id=branch_id,
                       agent_id="divide-conquer",
                       payload={"planned": len(subtasks),
                                "divided": True,
                                "per_branch": por_rama})
        return subtasks

    def _conquer(self, task: Task, branch_id: str) -> BranchResult:
        """Executes a leaf with the pluggable worker."""
        try:
            valor = self._worker(task)
            self._bus.emit("dc.conquered", contract_id=branch_id,
                           agent_id="divide-conquer",
                           payload={"purpose": task.purpose[:120]})
            return BranchResult(branch_id=branch_id, ok=True,
                                value=valor)
        except Exception as e:  # noqa: BLE001 — branch isolation
            self._bus.emit("dc.branch_failed", contract_id=branch_id,
                           agent_id="divide-conquer",
                           payload={"purpose": task.purpose[:120],
                                    "detail": str(e)[:200]})
            return BranchResult(branch_id=branch_id, ok=False,
                                detail=str(e)[:200])
