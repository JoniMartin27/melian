"""Tests for the platform server.

The platform-turn (arXiv 2609.00006, Rec-13/Client-Server): the
harness programmatically addressable — contracts, signals, state
and costs over HTTP. Stdlib HTTP server; the tests use the
internal client without network where they can, and real
curl/urllib in the E2E.
"""
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from melian.core.bus import EventBus, persist_bus, restore_bus
from melian.core.platform import HarnessServer
from melian.core.signals import SignalInbox
from datetime import datetime, timedelta, timezone
from melian.core.smc import (Contract, ContractState, Effect,
                          Postcondition, StateMachine)


@pytest.fixture()
def servidor(tmp_path):
    bus = EventBus()
    inbox = SignalInbox(tmp_path / "inbox.jsonl")
    server = HarnessServer(bus=bus, inbox=inbox, host="127.0.0.1",
                            port=0)
    server.start()
    yield server
    server.stop()


def _get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode())


def _post(url, body):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, json.loads(r.read().decode())


class TestReading:
    def test_health_responds(self, servidor):
        d = _get(f"{servidor.url}/health")
        assert d["ok"] is True
        assert d["service"] == "fde-harness"

    def test_the_bus_is_visible(self, servidor):
        servidor._bus.emit("test.event", contract_id="C-1",
                           agent_id="t", payload={"x": 1})
        d = _get(f"{servidor.url}/events")
        assert any(e["type"] == "test.event" for e in d["events"])

    def test_events_filter_by_contract(self, servidor):
        servidor._bus.emit("e.a", contract_id="C-1", agent_id="t",
                            payload={})
        servidor._bus.emit("e.b", contract_id="C-2", agent_id="t",
                            payload={})
        d = _get(f"{servidor.url}/events?contract_id=C-1")
        assert all(e["contract_id"] == "C-1" for e in d["events"])
        assert len(d["events"]) == 1


class TestSignals:
    def test_leave_signal_over_http(self, servidor):
        status, d = _post(
            f"{servidor.url}/signals",
            {"contract_id": "C-7", "body": {"orden": "pausa"},
             "sender": "telegram"})
        assert status == 200
        assert d["accepted"] is True
        # the signal is in the inbox (persisted)
        pend = servidor._inbox.pending("C-7")
        assert len(pend) == 1
        assert pend[0].body == {"orden": "pausa"}

    def test_malformed_signal_rejected(self, servidor):
        with pytest.raises(Exception):
            _post(f"{servidor.url}/signals", {"nada": True})


class TestContracts:
    def test_create_and_view_a_contract(self, servidor):
        status, d = _post(
            f"{servidor.url}/contracts",
            {"contract_id": "C-NEW", "purpose": "prueba http",
             "scope_paths": ["./x"], "budget_effects": 10,
             "allowed_commands": ["pytest"],
             "expires_hours": 2})
        assert status == 200
        assert d["state"] == "active"   # aprobado y activo
        d2 = _get(f"{servidor.url}/contracts/C-NEW")
        assert d2["contract"]["purpose"] == "prueba http"
        assert d2["contract"]["state"] == "active"

    def test_view_nonexistent_contract_404(self, servidor):
        try:
            _get(f"{servidor.url}/contracts/C-NOPE")
            assert False, "debio 404"
        except urllib.error.HTTPError as e:
            assert e.code == 404


class TestSeguridad:
    def test_only_the_declared_endpoints_exist(self, servidor):
        """No exposing the disk: undeclared endpoint -> 404."""
        try:
            _get(f"{servidor.url}/ficheros")
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 404


class TestAntiCSRF:
    def test_post_without_json_content_type_rejected(self, servidor):
        """A simple CSRF request (text/plain) does NOT pass (reviewer
        finding: the browser cannot send JSON without a preflight,
        and this server does not answer preflights)."""
        req = urllib.request.Request(
            f"{servidor.url}/signals",
            data=b"contract_id=C-1&body=x",
            headers={"Content-Type": "text/plain"},
            method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
            assert False, "debio 415"
        except urllib.error.HTTPError as e:
            assert e.code == 415

    def test_post_with_foreign_origin_rejected(self, servidor):
        req = urllib.request.Request(
            f"{servidor.url}/signals",
            data=json.dumps({"contract_id": "C-1",
                             "body": {}}).encode(),
            headers={"Content-Type": "application/json",
                     "Origin": "https://malicioso.example"},
            method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
            assert False, "debio 403"
        except urllib.error.HTTPError as e:
            assert e.code == 403
