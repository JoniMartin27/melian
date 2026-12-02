"""HarnessServer: the harness's platform interface.

.. note::
   Component of **Melian**. The platform-turn the corpus documents
   (arXiv 2609.00006): the harness stops being just a tool and
   becomes addressable — other systems (hosts, IDEs, triggers,
   other harnesses) operate with its contracts, signals and
   events over HTTP.

Surface (deliberately MINIMAL)
------------------------------
- ``GET /health`` — the harness is alive, and what it is.
- ``GET /events[?contract_id=...]`` — the bus, readable and
  filterable (external observability without opening the disk).
- ``POST /signals`` — leave a human signal from ANY channel (the
  Telegram↔harness bridge already exists as an inbox; now also
  over HTTP).
- ``POST /contracts`` + ``GET /contracts/{id}`` — create (draft
  approved immediately, with the footprint on the bus) and query.

What it does NOT expose (by design): the filesystem, remote
action execution, secrets. Stdlib only: http.server.

Use
---
>>> server = HarnessServer(bus=bus, inbox=inbox).start()
>>> print(server.url)         # http://127.0.0.1:<port>
>>> server.stop()
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from .bus import EventBus
from .signals import SignalInbox
from .smc import Contract, Effect, Postcondition, StateMachine
from datetime import datetime, timedelta, timezone


class HarnessServer:
    """The harness's platform HTTP server (see module docstring).

    Parameters
    ----------
    bus
       The shared EventBus — READ-ONLY over HTTP.
    inbox
       The shared SignalInbox — incoming POST signals land
       here (persisted like any channel).
    host, port
       Listen address (port=0: a free port is chosen).
    """

    service = "fde-harness"

    def __init__(self, bus: EventBus, inbox: SignalInbox,
                 host: str = "127.0.0.1", port: int = 0):
        self._bus = bus
        self._inbox = inbox
        self._host = host
        self._port = port
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._contracts: dict = {}   # id -> active Contract

    @property
    def url(self) -> str:
        if self._server is None:
            raise RuntimeError("server not started")
        return (f"http://{self._host}:"
                f"{self._server.server_address[1]}")

    def start(self) -> "HarnessServer":
        harness = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code: int, body: dict):
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type",
                                 "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self) -> dict:
                largo = int(self.headers.get("Content-Length", 0))
                if not largo:
                    return {}
                try:
                    return json.loads(self.rfile.read(largo))
                except json.JSONDecodeError:
                    return {}

            def do_GET(self):  # noqa: N802
                u = urlparse(self.path)
                if u.path == "/health":
                    self._reply(200, {"ok": True,
                                     "service": HarnessServer.service})
                    return
                if u.path == "/events":
                    qs = parse_qs(u.query)
                    filtro = qs.get("contract_id", [None])[0]
                    eventos = [
                        {"type": e.type_, "contract_id": e.contract_id,
                         "agent_id": e.agent_id,
                         "payload": e.payload,
                         "timestamp": e.timestamp, "sequence": e.sequence}
                        for e in harness._bus._history
                        if filtro is None
                        or e.contract_id == filtro]
                    self._reply(200, {"events": eventos})
                    return
                if u.path.startswith("/contracts/"):
                    cid = u.path.split("/contracts/", 1)[1]
                    contrato = harness._contracts.get(cid)
                    if contrato is None:
                        self._reply(404, {"error": "unknown contract"})
                        return
                    self._reply(200, {"contract": {
                        "contract_id": contrato.contract_id,
                        "purpose": contrato.purpose,
                        "state": contrato.state.value
                        if hasattr(contrato.state, "value")
                        else str(contrato.state),
                        "budget_effects": contrato.budget_effects,
                        "scope_paths": list(contrato.scope_paths),
                    }})
                    return
                self._reply(404, {"error": "not found"})

            def do_POST(self):  # noqa: N802
                # anti-CSRF:
                # a malicious browser can fire simple cross-origin
                # requests at localhost; it CANNOT set
                # Content-Type: application/json without a CORS
                # preflight (which this server never answers) —
                # requiring it closes the door. And Origin, if
                # present, must be localhost.
                ctype = self.headers.get("Content-Type", "")
                if "application/json" not in ctype:
                    self._reply(415, {"error": "Content-Type: "
                                             "application/json "
                                             "required"})
                    return
                origin = self.headers.get("Origin")
                if origin is not None and "://127.0.0.1" not in origin \
                        and "://localhost" not in origin:
                    self._reply(403, {"error": "Origin not allowed"})
                    return
                u = urlparse(self.path)
                if u.path == "/signals":
                    body = self._body()
                    if not body.get("contract_id") or "body" not in body:
                        self._reply(400, {"error": "contract_id and body "
                                          "are required"})
                        return
                    sig = harness._inbox.leave(
                        contract_id=str(body["contract_id"]),
                        body=dict(body["body"]),
                        sender=str(body.get("sender", "http")))
                    harness._bus.emit(
                        "signal.http", contract_id=sig.contract_id,
                        agent_id="harness-server",
                        payload={"signal_id": sig.signal_id,
                                 "sender": str(body.get("sender",
                                                        "http"))})
                    self._reply(200, {"accepted": True,
                                      "signal_id": sig.signal_id})
                    return
                if u.path == "/contracts":
                    body = self._body()
                    requeridos = ("contract_id", "purpose",
                                  "scope_paths", "budget_effects",
                                  "allowed_commands")
                    if not all(k in body for k in requeridos):
                        self._reply(400, {"error":
                                          f"missing fields of "
                                          f"{requeridos}"})
                        return
                    try:
                        contrato = Contract(
                            contract_id=str(body["contract_id"]),
                            purpose=str(body["purpose"]),
                            scope_paths=tuple(body["scope_paths"]),
                            allowed_effects=(Effect.READ, Effect.WRITE,
                                             Effect.EXECUTE,
                                             Effect.GIT_LOCAL),
                            allowed_commands=tuple(
                                body["allowed_commands"]),
                            forbidden_effects=(Effect.PUBLISH,),
                            budget_effects=int(body["budget_effects"]),
                            expires_at=(datetime.now(timezone.utc)
                                        + timedelta(hours=float(
                                            body.get("expires_hours", 8))
                                        )).isoformat(),
                            postconditions=(
                                Postcondition(id="ok",
                                              description="defined by "
                                              "the contract",
                                              check_command="true"),),
                        )
                        activo = StateMachine().approve(contrato)
                        harness._contracts[activo.contract_id] = activo
                        harness._bus.emit(
                            "contract.created",
                            contract_id=activo.contract_id,
                            agent_id="harness-server",
                            payload={"via": "http",
                                     "purpose": activo.purpose})
                        self._reply(200, {
                            "state": "active",
                            "contract_id": activo.contract_id})
                    except Exception as e:  # noqa: BLE001
                        self._reply(400, {"error": str(e)[:200]})
                    return
                self._reply(404, {"error": "not found"})

            def log_message(self, *args):
                pass   # the bus is the log; the server is silent

        self._server = ThreadingHTTPServer((self._host, self._port),
                                            Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
