"""Tests for best-of-N.

Run the same task N times, compare the results with a declared
criterion and keep the best. For critical contracts or vague specs:
N cheap parallel attempts vs one expensive retry-loop attempt.
"""
import pytest

from melian.core.bestof import BestOfN, ExecutionAttempt


def siempre_pasa(texto: str = "ok") -> ExecutionAttempt:
    return ExecutionAttempt(attempt_id="a", output=texto, passed=True)


def siempre_falla() -> ExecutionAttempt:
    return ExecutionAttempt(attempt_id="a", output="roto", passed=False)


class TestBestOfN:
    def test_keeps_the_attempt_that_passes(self):
        bon = BestOfN(n=3)
        results = list(bon.run(
            task="fix del bug",
            attempts=[siempre_pasa, siempre_falla, siempre_falla],
        ))
        winner = bon.pick(results)
        assert winner is not None
        assert winner.passed

    def test_if_none_passes_the_winner_is_none(self):
        bon = BestOfN(n=2)
        results = list(bon.run(task="x", attempts=[siempre_falla, siempre_falla]))
        assert bon.pick(results) is None

    def test_tiebreak_by_declared_criterion(self):
        """The criterion declares what 'better' is: here, shorter output."""
        bon = BestOfN(n=3)
        attempts = [
            lambda i=0: ExecutionAttempt(attempt_id=str(i), output="respuesta larguisima del modelo", passed=True),
            lambda i=1: ExecutionAttempt(attempt_id=str(i), output="ok", passed=True),
            lambda i=2: ExecutionAttempt(attempt_id=str(i), output="respuesta media", passed=True),
        ]
        results = list(bon.run(task="x", attempts=attempts))
        winner = bon.pick(results, key=lambda r: len(r.output))
        assert winner.output == "ok"

    def test_all_attempts_are_recorded(self):
        """Discarded attempts are not thrown away: they remain for audit."""
        bon = BestOfN(n=3)
        results = list(bon.run(task="x", attempts=[siempre_pasa, siempre_falla, siempre_pasa]))
        assert len(results) == 3
        assert all(r.attempt_id for r in results)

    def test_exceptions_from_one_attempt_do_not_kill_the_batch(self):
        """An attempt that blows up is recorded as failed; the rest continue."""
        def explota():
            raise RuntimeError("boom")
        bon = BestOfN(n=2)
        results = list(bon.run(
            task="x",
            attempts=[explota, lambda: siempre_pasa("sobrevivi")],
        ))
        winner = bon.pick(results)
        assert winner is not None and winner.output == "sobrevivi"
        # the explosive attempt is recorded as a failure
        fallados = [r for r in results if not r.passed]
        assert len(fallados) == 1
        assert "boom" in fallados[0].output
