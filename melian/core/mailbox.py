"""ContractMailbox: directed messages between contracts.

.. note::
   Component of **Melian**. Answers the question: "so how do
   two subcontracts talk to each other if they are isolated by
   design?"

Isolation preserved
---------------------
- A contract only receives messages if it **subscribed**
  (explicit opt-in): nobody can push state at it without its
  permission.
- The sender does not touch the recipient's state: it only leaves a
  message in its queue.
- Messages travel as events on the bus (`mail.sent`,
  `mail.received`) — auditable and the inbox is rebuilt
  from the persisted bus after a restart (no volatile state).

Use
---
>>> mb = ContractMailbox(bus=bus)
>>> mb.subscribe("C-A")                        # C-A accepts mail
>>> mb.send(from_id="C-B", to_id="C-A", body={"merge": "ready"})
>>> for msg in mb.receive("C-A"): ...           # receiving is destructive
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .bus import EventBus


@dataclass(frozen=True)
class MailboxMessage:
    """A directed message between contracts."""

    from_id: str
    to_id: str
    body: dict
    message_id: str = ""      # dedupe: same id = same message


class ContractMailbox:
    """Mail queue between contracts on the bus (see docstring).

    Parameters
    ----------
    bus
       The shared EventBus: messages are events, so the
       inbox is rebuilt from the persisted history.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._subscribers: set[str] = set()
        self._received: set[str] = set()   # ids already delivered

    def subscribe(self, contract_id: str) -> None:
        """Opt-in: the contract accepts receiving mail."""
        self._subscribers.add(contract_id)

    def send(self, from_id: str, to_id: str, body: dict,
             message_id: str = "") -> Optional[MailboxMessage]:
        """Leaves a message for `to_id` (if it accepts mail).

        If the recipient is not subscribed, the message is NOT
        delivered — isolation — but the attempt IS audited.
        """
        from uuid import uuid4
        msg = MailboxMessage(
            from_id=from_id, to_id=to_id, body=dict(body),
            message_id=message_id or uuid4().hex[:12])
        entregado = to_id in self._subscribers
        self._bus.emit(
            "mail.sent", contract_id=to_id, agent_id=from_id,
            payload={"message_id": msg.message_id,
                     "from_id": from_id, "to_id": to_id,
                     "delivered": entregado, "body": dict(body)})
        if entregado:
            self.deliver(msg)   # to the recipient's queue
        return msg if entregado else None

    def deliver(self, msg: MailboxMessage) -> None:
        """Internal delivery (for dedupe): records the message."""
        if msg.to_id not in self._subscribers:
            return
        self._bus.emit(
            "mail.delivered", contract_id=msg.to_id,
            agent_id=msg.from_id,
            payload={"message_id": msg.message_id,
                     "from_id": msg.from_id, "to_id": msg.to_id,
                     "body": dict(msg.body)})

    def receive(self, contract_id: str) -> list:
        """Collects (destructively) the contract's pending mail.

        The inbox derives from the bus: all uncollected
        mail.delivered. Dedupe by message_id. Rebuildable after a
        restart.
        """
        pendientes = []
        vistos = set()
        for e in self._bus._history:
            if (e.type_ == "mail.delivered"
                    and e.contract_id == contract_id):
                mid = e.payload.get("message_id", "")
                if mid in self._received or mid in vistos:
                    continue   # already delivered in an earlier receive
                vistos.add(mid)
                pendientes.append(MailboxMessage(
                    from_id=e.payload.get("from_id", ""),
                    to_id=contract_id,
                    body=dict(e.payload.get("body", {})),
                    message_id=mid))
        for m in pendientes:
            self._received.add(m.message_id)
            self._bus.emit(
                "mail.received", contract_id=contract_id,
                agent_id=m.from_id,
                payload={"message_id": m.message_id})
        return pendientes
