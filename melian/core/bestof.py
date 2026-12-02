"""Best-of-N: run, compare, keep the best.

.. note::
   Component of **Melian** (open source standard). Idea distilled
   for critical contracts or ambiguous specs,
   N independent attempts + a declared criterion beat a single
   attempt with a retry loop.

Typical use
-----------
>>> bon = BestOfN(n=3)
>>> results = list(bon.run(task="fix the bug", attempts=[fn1, fn2, fn3]))
>>> winner = bon.pick(results)          # the one that passes checks
>>> winner = bon.pick(results, key=lambda r: len(r.output))  # + tiebreak

Design
------
- Each attempt produces an :class:`ExecutionAttempt` with its
  output and whether it passed its checks. Exceptions in one
  attempt do NOT kill the batch: they remain a failed attempt
  with the error as output.
- ``pick`` requires passing checks; ``key`` declares the tiebreak
  (what counts as "better" is decided by the contract, not the
  harness).
- All attempts (including discarded ones) are recorded: auditable and comparable.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class ExecutionAttempt:
    """The result of ONE attempt to run the task."""
    attempt_id: str
    output: str
    passed: bool          # its checks/postconditions passed
    detail: str = ""


class BestOfN:
    """Runs the same task N times and keeps the best.

    Parameters
    ----------
    n
       Expected number of attempts (documentational: ``run``
       executes whatever functions it receives; n validates the
       contract's intent).
    """

    def __init__(self, n: int = 2):
        if n < 1:
            raise ValueError("n must be >= 1")
        self.n = n

    def run(self, task: str, attempts: list):
        """Runs the attempts; yields ExecutionAttempts.

        An attempt that raises is recorded as failed (output = the
        error): the batch continues with the rest.
        """
        results = []
        for i, fn in enumerate(attempts):
            try:
                res = fn()
                # functions may return str or an Attempt directly
                if isinstance(res, ExecutionAttempt):
                    attempt = ExecutionAttempt(
                        attempt_id=f"{i}", output=res.output,
                        passed=res.passed, detail=res.detail)
                else:
                    attempt = ExecutionAttempt(
                        attempt_id=f"{i}", output=str(res), passed=True)
            except Exception as e:
                attempt = ExecutionAttempt(
                    attempt_id=f"{i}", output=str(e)[:200], passed=False)
            results.append(attempt)
            yield attempt

    def pick(self, results, key: Optional[Callable] = None) -> Optional[ExecutionAttempt]:
        """Picks the best attempt: first to pass, tiebreak via key.

        Without ``key``: the first one that passes. With ``key``:
        the minimum among those that pass (the criterion declares
        what is better). None if none passed — the contract
        decides whether to retry.
        """
        pasados = [r for r in results if r.passed]
        if not pasados:
            return None
        if key is not None:
            return min(pasados, key=key)
        return pasados[0]
