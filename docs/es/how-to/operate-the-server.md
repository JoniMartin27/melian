> 🌐 [English](../../how-to/operate-the-server.md) · **Español** — la versión inglesa es la autoritativa

# How-to: operar el servidor de plataforma

Expón el harness por HTTP: eventos, señales, contratos — para disparadores externos, puentes u otros sistemas.

```python
from melian.core.bus import EventBus
from melian.core.signals import SignalInbox
from melian.core.platform import HarnessServer

server = HarnessServer(bus=bus, inbox=inbox).start()
print(server.url)   # http://127.0.0.1:<port>
```

| Endpoint | Qué |
|---|---|
| `GET /health` | liveness + id del servicio |
| `GET /events?contract_id=C-1` | el bus, legible y filtrable |
| `GET /contracts/{id}` | estado y términos del contrato |
| `POST /signals` | deja una señal humana desde cualquier canal (buzón persistente) |
| `POST /contracts` | crea + aprueba un contrato |

Postura de seguridad: bindea a 127.0.0.1; los POST exigen `Content-Type: application/json` (bloquea las simple-requests CSRF del navegador) y rechazan `Origin` no-localhost; sin acceso al sistema de ficheros, sin ejecución remota, sin secretos — la superficie es deliberadamente mínima.
