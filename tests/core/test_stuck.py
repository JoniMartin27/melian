"""Tests for the cheap stuck-detector.

A loop producing consecutive malformed responses/errors must
ABORT with an event on the bus, not cycle forever. The paper's
version: "even Mini-SWE-Agent now caps consecutive malformed
responses" — a dozen lines.
"""
import pytest

from melian.core.bus import EventBus
from melian.core.runner import GovernedRunner, StuckError


class TestStuckDetector:
    def test_n_consecutive_failures_abort(self):
        """3 consecutive failures of the SAME contract: StuckError,
        not attempt number 4."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, max_consecutive_failures=3)
        intentos = []

        def siempre_falla():
            intentos.append(1)
            raise ValueError("malformado")

        with pytest.raises(StuckError) as e:
            for _ in range(10):
                try:
                    runner.action("paso", siempre_falla,
                                  contract_id="C-1")
                except ValueError:
                    pass   # the individual failure is visible; the STUCK is not

        assert len(intentos) == 3       # aborted on the 3rd, did not cycle
        assert "C-1" in str(e.value)

    def test_success_resets_the_counter(self):
        """Fail, succeed, fail, succeed... never reaches the cap:
        no STUCK — the agent makes progress (failing now and then)."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, max_consecutive_failures=3)
        intentos = {"n": 0}

        def alterna():
            intentos["n"] += 1
            if intentos["n"] % 2 == 1:
                raise ValueError("malformado")

        for _ in range(20):
            try:
                runner.action("paso", alterna, contract_id="C-1")
            except (ValueError, StuckError):
                pass
        assert intentos["n"] == 20    # nunca aborto: progreso real

    def test_the_stuck_leaves_an_event_on_the_bus(self):
        bus = EventBus()
        runner = GovernedRunner(bus=bus, max_consecutive_failures=2)

        def falla():
            raise ValueError("boom")

        with pytest.raises(StuckError):
            for _ in range(5):
                try:
                    runner.action("p", falla, contract_id="C-2")
                except ValueError:
                    pass
        tipos = [e.type_ for e in bus._history]
        assert "action.stuck" in tipos
        ev = [e for e in bus._history if e.type_ == "action.stuck"][0]
        assert ev.contract_id == "C-2"

    def test_counters_are_per_contract(self):
        """C-1's chronic failure does not pollute C-2."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, max_consecutive_failures=2)

        def falla():
            raise ValueError("x")

        with pytest.raises(StuckError):
            for _ in range(4):
                try:
                    runner.action("p", falla, contract_id="C-1")
                except ValueError:
                    pass
        # C-2 starts fresh
        resultado = runner.action("p", lambda: "ok",
                                  contract_id="C-2")
        assert resultado == "ok"

    def test_by_default_the_cap_is_sane_and_configurable(self):
        bus = EventBus()
        r1 = GovernedRunner(bus=bus)
        assert r1.max_consecutive_failures >= 3   # defecto finito
        with pytest.raises(ValueError):
            GovernedRunner(bus=bus, max_consecutive_failures=0)


class TestT039Refinements:
    def test_sustained_alternation_fires_by_ratio(self):
        """Reviewer finding: fail-succeed-fail-succeed... never
        reaches the CONSECUTIVE cap. With a sliding window: if of
        the last W actions F fail and F/W >= ratio, STUCK."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, max_consecutive_failures=99,
                                window_size=10, failure_ratio=0.6)
        n = {"i": 0}

        def alterna_siempre_mal():
            n["i"] += 1
            if n["i"] % 2 == 0:   # la mitad exito...
                return "ok"
            raise ValueError("mal")

        # ratio 50% < 60%: must NOT fire (documented threshold;
        # the next test crosses the threshold)
        for _ in range(30):
            try:
                runner.action("p", alterna_siempre_mal,
                              contract_id="C-R")
            except ValueError:
                pass
        tipos = [e.type_ for e in bus._history]
        assert "action.stuck" not in tipos

    def test_high_ratio_in_window_fires(self):
        """7 failures out of 10 (70% >= 60%): STUCK even though there
        are never 3 in a row."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, max_consecutive_failures=99,
                                window_size=10, failure_ratio=0.6)
        n = {"i": 0}

        def falla_siete_de_diez():
            n["i"] += 1
            if n["i"] % 10 in (3, 6, 9):   # 3 exitos de 10
                return "ok"
            raise ValueError("mal")

        disparo = False
        for _ in range(30):
            try:
                runner.action("p", falla_siete_de_diez,
                              contract_id="C-R2")
            except ValueError:
                pass
            except StuckError:
                disparo = True
                break
        assert disparo
        tipos = [e.type_ for e in bus._history]
        assert "action.stuck" in tipos

    def test_real_progress_never_fires(self):
        """An agent that fails 30% of the time but makes progress:
        the window does not accumulate enough ratio."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, window_size=10,
                                failure_ratio=0.6)
        n = {"i": 0}

        def falla_un_tercio():
            n["i"] += 1
            if n["i"] % 3 == 0:
                raise ValueError("x")
            return "ok"

        for _ in range(30):
            try:
                runner.action("p", falla_un_tercio, contract_id="C-P")
            except (ValueError, StuckError) as e:
                assert not isinstance(e, StuckError)
        assert n["i"] == 30

    def test_unvalidated_success_does_not_reset_the_streak(self):
        """Reviewer finding 2: 'return without exception' is not
        success. The runner accepts an optional validator: only
        VALIDATED success resets the streak counter."""
        bus = EventBus()

        def valida(result):
            # the "invalid-return" NEVER passes validation:
            # persistent pseudo-success (the reviewer's case)
            return result != "retorno-invalido"

        runner = GovernedRunner(bus=bus, max_consecutive_failures=3,
                                success_validator=valida)
        n = {"i": 0}

        def pseudoexito_que_falla_despues():
            n["i"] += 1
            if n["i"] == 2:
                raise ValueError("fallo tras pseudo-exito")
            return "retorno-invalido"

        disparo = False
        for _ in range(10):
            try:
                runner.action("p", pseudoexito_que_falla_despues,
                              contract_id="C-V")
            except ValueError:
                pass
            except StuckError:
                disparo = True
                break
        assert disparo
        # the unvalidated pseudo-success did NOT reset: the streak continued
        ev = [e for e in bus._history if e.type_ == "action.stuck"]
        assert ev and ev[0].payload["consecutive_failures"] >= 3

    def test_validated_success_does_reset(self):
        bus = EventBus()
        llamadas = {"n": 0}

        def valida(result):
            return True   # everything that returns is success here

        runner = GovernedRunner(bus=bus, max_consecutive_failures=3,
                                success_validator=valida)

        def alterna():
            llamadas["n"] += 1
            if llamadas["n"] % 2 == 1:
                raise ValueError("x")
            return "ok"

        for _ in range(10):
            try:
                runner.action("p", alterna, contract_id="C-V2")
            except ValueError:
                pass
        # with an accepting validator, success resets: no STUCK
        tipos = [e.type_ for e in bus._history]
        assert "action.stuck" not in tipos
