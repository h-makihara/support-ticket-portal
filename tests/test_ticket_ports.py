"""Ticket workflows using provider-independent values."""

from dataclasses import replace

import pytest

from backend.application.errors import IntegrationError, PortalError
from backend.application.ticket_commands import TicketCommands
from backend.application.ticket_queries import TicketQueries
from backend.application.tickets import TicketChange, TicketState
from backend.domain.models.session import SessionData
from backend.domain.models.ticket import Assignee, Ticket, TicketCustomFields

SESSION = SessionData(7, "user", "Name", "opaque", "")
TICKET = Ticket(1, "report", "報告書", "Subject", "Body", "対応中", 2, "Normal",
                None, "", "", TicketCustomFields(customer_id="1"))


class Members:
    async def roles(self, user_id):
        return {"support"}

    async def support_ids(self):
        return {7}


class Statuses:
    def resolve(self, key):
        return {"open": 10, "in_progress": 20}.get(key)


async def test_queue_filters_before_paging_and_limits_history_calls():
    class Reader:
        async def list_tickets(self, status_id, *, active_only):
            assert active_only and status_id is None
            return [
                replace(TICKET, id=3, assignee=Assignee(9, "Sales")),
                TICKET,
                replace(TICKET, id=2),
            ]

        async def latest_responder(self, ticket_id, support_ids):
            calls.append(ticket_id)
            raise IntegrationError()

    calls = []
    service = TicketQueries(SESSION, Members(), Reader(), Statuses())
    result = await service.list_tickets("", True, 1, 1)
    assert calls == [2]
    assert result["tickets"][0]["latest_support_responder"] is None
    assert result["pagination"]["total_count"] == 2


async def test_claim_verifies_both_assignee_and_status():
    class Writer:
        async def update(self, ticket_id, change):
            assert ticket_id == 1
            assert change == TicketChange(status_id=20, assignee_id=7)

        async def state(self, ticket_id):
            return TicketState(status_id=20, assignee_id=8)

    service = TicketCommands(SESSION, Members(), Writer(), Statuses())
    with pytest.raises(PortalError) as exc:
        await service.claim(1)
    assert exc.value.status_code == 409
