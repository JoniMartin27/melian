# How-to: operate the platform server

> 🌐 **English** · [Español](../es/how-to/operate-the-server.md)

Expose the harness over HTTP: events, signals, contracts — for external triggers, bridges, or other systems.

```python
from melian.core.bus import EventBus
from melian.core.signals import SignalInbox
from melian.core.platform import HarnessServer

server = HarnessServer(bus=bus, inbox=inbox).start()
print(server.url)   # http://127.0.0.1:<port>
```

| Endpoint | What |
|---|---|
| `GET /health` | liveness + service id |
| `GET /events?contract_id=C-1` | the bus, readable and filterable |
| `GET /contracts/{id}` | contract state and terms |
| `POST /signals` | leave a human signal from any channel (persisted inbox) |
| `POST /contracts` | create + approve a contract |

Security posture: binds 127.0.0.1; POSTs require `Content-Type: application/json` (blocks browser CSRF simple-requests) and reject non-localhost `Origin`; no filesystem access, no remote execution, no secrets — the surface is deliberately minimal.
