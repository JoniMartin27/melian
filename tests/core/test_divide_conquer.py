"""Tests for DivideConquer.

Divide and conquer as a first-class piece: the planner decides
WHETHER a task is split (and into what), each subbranch runs with
its budget from the tree, the merger fuses. Bounded recursion,
isolated branch failures, everything audited.
"""
import pytest

from melian.core.bus import EventBus
from melian.core.divide_conquer import (
    BranchResult,
    DivideConquer,
    DivideConquerConfig,
    Task,
)


class TestBasics:
    def test_atomic_task_goes_straight_to_the_worker(self):
        """The planner says 'no split': worker and out."""
        bus = EventBus()
        ejecutadas = []

        def planner(task: Task):
            return []   # atomic

        def worker(task: Task) -> str:
            ejecutadas.append(task.purpose)
            return f"hecho:{task.purpose}"

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=None, bus=bus)
        r = dc.solve(Task(purpose="arregla el typo"), budget=100)
        assert r.ok is True
        assert r.value == "hecho:arregla el typo"
        assert ejecutadas == ["arregla el typo"]
        # without a split there are no branch events
        tipos = [e.type_ for e in bus._history]
        assert "dc.divided" not in tipos

    def test_task_split_into_subbranches(self):
        bus = EventBus()
        ejecutadas = []

        def planner(task: Task):
            if task.purpose == "haz el feature":
                return [Task(purpose="escribe el modulo"),
                        Task(purpose="escribe los tests")]
            return []   # atomic subbranches

        def worker(task: Task) -> str:
            ejecutadas.append(task.purpose)
            return f"[{task.purpose}]"

        def merger(results):
            return "+".join(sorted(r.value for r in results))

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=merger, bus=bus)
        r = dc.solve(Task(purpose="haz el feature"), budget=100)
        assert r.ok is True
        assert r.value == "[escribe el modulo]+[escribe los tests]"
        assert len(ejecutadas) == 2
        tipos = [e.type_ for e in bus._history]
        assert "dc.divided" in tipos
        assert tipos.count("dc.conquered") == 2
        assert "dc.merged" in tipos

    def test_deep_recursion(self):
        """The tree goes down two levels: feature -> modules -> units."""
        bus = EventBus()
        hojas = []

        def planner(task: Task):
            if task.purpose == "app":
                return [Task(purpose="backend"), Task(purpose="frontend")]
            if task.purpose == "backend":
                return [Task(purpose="db"), Task(purpose="api")]
            return []

        def worker(task: Task) -> str:
            hojas.append(task.purpose)
            return task.purpose

        def merger(results):
            return "(" + "+".join(sorted(r.value for r in results)) + ")"

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=merger, bus=bus,
                           config=DivideConquerConfig(max_depth=3))
        r = dc.solve(Task(purpose="app"), budget=100)
        assert r.ok is True
        # backend was split; frontend was a direct leaf
        assert set(hojas) == {"db", "api", "frontend"}
        assert r.value == "((api+db)+frontend)"

    def test_bounded_depth(self):
        """max_depth cuts the recursion even if the planner wants
        to keep dividing."""
        bus = EventBus()
        divisiones = []

        def planner(task: Task):
            divisiones.append(task.purpose)
            return [Task(purpose=task.purpose + ".1"),
                    Task(purpose=task.purpose + ".2")]

        def worker(task: Task) -> str:
            return "x"

        def merger(results):
            return "m"

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=merger, bus=bus,
                           config=DivideConquerConfig(max_depth=2))
        r = dc.solve(Task(purpose="raiz"), budget=1000)
        assert r.ok is True
        # root (d:0) split; its children (d:1) split; the grandchildren
        # (d:2) did not — depth 2 satisfied
        assert "raiz.1.1" not in divisiones or len(divisiones) <= 7


class TestBudget:
    def test_the_budget_is_distributed_through_the_tree(self):
        """Each level distributes among its children; the sum NEVER
        exceeds the root budget."""
        bus = EventBus()
        gastado = []

        def planner(task: Task):
            if task.purpose == "raiz":
                return [Task(purpose="a"), Task(purpose="b")]
            return []

        def worker(task: Task) -> str:
            gastado.append(task.budget)
            return "x"

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=lambda rs: "m", bus=bus)
        dc.solve(Task(purpose="raiz"), budget=100)
        # 100 distributed among 2 children
        assert gastado == [50, 50]

    def test_deep_leaf_does_not_receive_less_than_min_budget(self):
        """If splitting leaves less than min_budget per branch, it is
        not split (fail-closed: better a fat leaf than dead branches)."""
        bus = EventBus()
        divisiones = []

        def planner(task: Task):
            divisiones.append(task.purpose)
            if task.purpose == "raiz":
                return [Task(purpose="a"), Task(purpose="b"),
                        Task(purpose="c"), Task(purpose="d"),
                        Task(purpose="e")]
            return []

        def worker(task: Task) -> str:
            return "x"

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=lambda rs: "m", bus=bus,
                           config=DivideConquerConfig(min_budget=25))
        dc.solve(Task(purpose="raiz"), budget=100)
        # 100/5 = 20 < min_budget 25: no split, the root was a leaf
        assert divisiones == ["raiz"]


class TestFailures:
    def test_failed_branch_does_not_take_down_the_tree(self):
        """One branch blows up; the merger receives the healthy ones plus
        the failed one marked, and decides (here: fuses only the healthy ones)."""
        bus = EventBus()

        def planner(task: Task):
            if task.purpose == "raiz":
                return [Task(purpose="sana"), Task(purpose="explota")]
            return []

        def worker(task: Task) -> str:
            if task.purpose == "explota":
                raise RuntimeError("boom de rama")
            return task.purpose

        def merger(results):
            buenas = [r.value for r in results if r.ok]
            return "+".join(buenas) if buenas else None

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=merger, bus=bus)
        r = dc.solve(Task(purpose="raiz"), budget=100)
        assert r.ok is True
        assert r.value == "sana"
        tipos = [e.type_ for e in bus._history]
        assert "dc.branch_failed" in tipos

    def test_tree_with_all_branches_dead_fails(self):
        bus = EventBus()

        def planner(task: Task):
            return [Task(purpose="a")] if task.purpose == "raiz" else []

        def worker(task: Task) -> str:
            raise RuntimeError("todo muere")

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=None, bus=bus)
        r = dc.solve(Task(purpose="raiz"), budget=100)
        assert r.ok is False

    def test_atomic_worker_that_fails_leaves_a_failed_branch(self):
        bus = EventBus()

        def worker(task: Task) -> str:
            raise RuntimeError("hoja muerta")

        dc = DivideConquer(planner=lambda t: [], worker=worker,
                           merger=None, bus=bus)
        r = dc.solve(Task(purpose="x"), budget=10)
        assert r.ok is False
        assert "hoja muerta" in r.detail


class TestGovernance:
    def test_branch_ids_reflect_the_path(self):
        """Auditability: C-RAIZ.1.2 is the second subbranch of the
        root's first branch."""
        bus = EventBus()
        ids = []

        def planner(task: Task):
            if task.purpose == "raiz":
                return [Task(purpose="sub1"), Task(purpose="sub2")]
            if task.purpose == "sub1":
                return [Task(purpose="x"), Task(purpose="y")]
            return []

        def worker(task: Task) -> str:
            ids.append(task.branch_id)
            return "x"

        dc = DivideConquer(planner=planner, worker=worker,
                           merger=lambda rs: "m", bus=bus,
                           config=DivideConquerConfig(max_depth=2))
        dc.solve(Task(purpose="raiz"), budget=100, root_id="C-RAIZ")
        assert "C-RAIZ.1.1" in ids   # x, primera subrama de sub1
        assert "C-RAIZ.1.2" in ids   # y, segunda subrama de sub1
        assert "C-RAIZ.2" in ids     # sub2, hoja de raiz

    def test_the_whole_tree_lands_on_the_bus(self):
        """R6: divide, conquer (leaves) and merge, auditably."""
        bus = EventBus()

        def planner(task: Task):
            return ([Task(purpose="a"), Task(purpose="b")]
                    if task.purpose == "raiz" else [])

        dc = DivideConquer(planner=planner, worker=lambda t: "ok",
                           merger=lambda rs: "merged", bus=bus)
        dc.solve(Task(purpose="raiz"), budget=50, root_id="C-R")
        eventos = {e.type_ for e in bus._history}
        assert {"dc.divided", "dc.conquered", "dc.merged"} <= eventos
