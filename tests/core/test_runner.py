"""Tests for GovernedRunner .

Every work action goes through policy (fail-closed) and leaves
events on the bus with contract_id: the Watchtower gets to see the
agent's real work.
"""
import json
from pathlib import Path

import pytest

from melian.core.bus import EventBus
from melian.core.policy import Action as PolicyAction
from melian.core.policy import Policy, PolicyEngine
from melian.core.runner import GovernedRunner, NeedsApproval, PolicyDenied


def politica(accion_vetada: str = "publicar") -> Policy:
    return Policy(
        name="test-politica",
        rules=(
            Policy.Rule(
                name="veta-publicar",
                condition=f"action == '{accion_vetada}'",
                action=PolicyAction.DENY,
            ),
            Policy.Rule(
                name="aprobar-pago",
                condition="action == 'gastar_dinero'",
                action=PolicyAction.REQUIRE_APPROVAL,
            ),
        ),
        default_action=PolicyAction.ALLOW,
    )


class TestActionsGobernadas:
    def test_allowed_action_runs_and_emits_events(self):
        bus = EventBus()
        runner = GovernedRunner(bus=bus, policy_engine=PolicyEngine(politica()))
        ejecutado = []
        r = runner.action("correr_tests", lambda: ejecutado.append(1) or "ok",
                          contract_id="C-1", context={"step": "verificacion"})
        assert r == "ok" and ejecutado == [1]
        tipos = [e.type_ for e in bus.history_for("C-1")]
        assert "action.started" in tipos and "action.completed" in tipos

    def test_denied_action_does_NOT_run_the_function(self):
        """Fail-closed: the gate cuts before touching anything."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, policy_engine=PolicyEngine(politica()))
        llamada = []
        with pytest.raises(PolicyDenied):
            runner.action("publicar", lambda: llamada.append(1),
                          contract_id="C-1")
        assert llamada == []  # jamas se ejecuto
        tipos = [e.type_ for e in bus.history_for("C-1")]
        assert "action.denied" in tipos
        assert "action.started" not in tipos  # ni siquiera empezo

    def test_require_approval_without_approver_denies(self):
        bus = EventBus()
        runner = GovernedRunner(bus=bus, policy_engine=PolicyEngine(politica()))
        with pytest.raises(NeedsApproval):
            runner.action("gastar_dinero", lambda: "x", contract_id="C-1")

    def test_require_approval_with_approver_passes(self):
        bus = EventBus()
        runner = GovernedRunner(bus=bus, policy_engine=PolicyEngine(politica()))
        r = runner.action("gastar_dinero", lambda: "hecho",
                          contract_id="C-1", context={"approved_by": "pdasilva22"})
        assert r == "hecho"

    def test_the_action_failure_is_recorded(self):
        """The Watchtower needs to see failures: action.failed."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, policy_engine=PolicyEngine(politica()))
        def explota():
            raise RuntimeError("test roto")
        with pytest.raises(RuntimeError):
            runner.action("correr_tests", explota, contract_id="C-1")
        eventos = bus.history_for("C-1")
        fallo = [e for e in eventos if e.type_ == "action.failed"][0]
        assert "test roto" in fallo.payload["error"]

    def test_the_event_carries_attribution(self):
        """who did which action on which contract."""
        bus = EventBus()
        runner = GovernedRunner(bus=bus, agent_id="hermes-1")
        runner.action("commit", lambda: "ok", contract_id="C-9")
        e = [e for e in bus.history_for("C-9") if e.type_ == "action.completed"][0]
        assert e.agent_id == "hermes-1"
        assert e.payload["action"] == "commit"


class TestCLI:
    def test_the_cli_governs_a_real_command(self, tmp_path: Path):
        """melian-govern: real subprocess → instrumented action on the bus."""
        import subprocess, sys as _sys
        bus_file = tmp_path / "bus.jsonl"
        repo_root = Path(__file__).resolve().parents[2]  # nunca rutas fijas
        r = subprocess.run(
            [_sys.executable, "-m", "melian.govern",
             "--contract", "C-CLI",
             "--action", "saludar",
             "--bus", str(bus_file),
             # portable: `echo` is a shell builtin on Windows, not a binary
             "--", _sys.executable, "-c", "print('hola desde la accion')"],
            cwd=repo_root,
            capture_output=True, text=True, timeout=60,
        )
        assert r.returncode == 0, r.stderr[-400:]
        assert "hola desde la accion" in r.stdout
        # the persisted bus has the action's events
        from melian.core.bus import restore_bus
        bus = restore_bus(bus_file)
        tipos = [e.type_ for e in bus.history_for("C-CLI")]
        assert "action.started" in tipos and "action.completed" in tipos
