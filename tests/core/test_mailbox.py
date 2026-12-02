"""Tests for the Mailbox: directed messages between contracts.

Subcontract isolation is preserved: a contract only receives
messages if it explicitly SUBSCRIBED (opt-in), and the sender
cannot touch the recipient's state — only leave a message in
its queue.
"""
from pathlib import Path

import pytest

from melian.core.bus import EventBus
from melian.core.mailbox import ContractMailbox, MailboxMessage


class TestMailbox:
    def test_leaves_and_collects_a_message(self):
        mb = ContractMailbox(bus=EventBus())
        mb.subscribe("C-A")   # opt-in explicito
        mb.send(from_id="C-B", to_id="C-A",
                body={"dato": "sync-me"})
        pend = mb.receive("C-A")
        assert len(pend) == 1
        assert pend[0].body == {"dato": "sync-me"}
        assert pend[0].from_id == "C-B"

    def test_collecting_is_destructive(self):
        mb = ContractMailbox(bus=EventBus())
        mb.subscribe("C-A")
        mb.send(from_id="C-B", to_id="C-A", body={"n": 1})
        mb.receive("C-A")
        assert mb.receive("C-A") == []

    def test_without_subscription_receives_nothing(self):
        """Isolation: nobody delivers to whoever did not ask."""
        mb = ContractMailbox(bus=EventBus())
        mb.send(from_id="C-B", to_id="C-A", body={"n": 1})
        assert mb.receive("C-A") == []

    def test_the_sender_cannot_forge_a_destination_by_subscribing(self):
        """C-A subscribed; C-B sends to C-A — C-B does not see the
        message even though it is on the bus (it belongs to C-A)."""
        mb = ContractMailbox(bus=EventBus())
        mb.subscribe("C-A")
        mb.send(from_id="C-B", to_id="C-A", body={"secreto": 1})
        assert mb.receive("C-B") == []   # no es suyo
        assert len(mb.receive("C-A")) == 1

    def test_messages_leave_events_on_the_bus(self):
        """Auditable: mail.sent and mail.received on the bus."""
        bus = EventBus()
        mb = ContractMailbox(bus=bus)
        mb.subscribe("C-A")
        mb.send(from_id="C-B", to_id="C-A", body={})
        mb.receive("C-A")
        tipos = [e.type_ for e in bus._history]
        assert "mail.sent" in tipos
        assert "mail.received" in tipos

    def test_multiple_messages_in_order(self):
        mb = ContractMailbox(bus=EventBus())
        mb.subscribe("C-A")
        for i in range(3):
            mb.send(from_id="C-B", to_id="C-A", body={"i": i})
        pend = mb.receive("C-A")
        assert [m.body["i"] for m in pend] == [0, 1, 2]

    def test_dedupe_by_message_id(self):
        """The same message delivered twice is not duplicated."""
        mb = ContractMailbox(bus=EventBus())
        mb.subscribe("C-A")
        msg = MailboxMessage(from_id="C-B", to_id="C-A",
                             body={"n": 1}, message_id="m-1")
        mb.deliver(msg)
        mb.deliver(msg)
        pend = mb.receive("C-A")
        assert len(pend) == 1

    def test_persisted_mailbox_survives_the_restart(self, tmp_path: Path):
        """Like everything in the harness: state lives on disk."""
        from melian.core.bus import persist_bus, restore_bus
        path = tmp_path / "bus.jsonl"
        bus = EventBus()
        mb = ContractMailbox(bus=bus)
        mb.subscribe("C-A")
        mb.send(from_id="C-B", to_id="C-A", body={"n": 1})
        persist_bus(bus, path)
        bus2 = restore_bus(path)
        mb2 = ContractMailbox(bus=bus2)
        # the mailbox inbox is rebuilt from the persisted bus
        assert len(mb2.receive("C-A")) == 1
