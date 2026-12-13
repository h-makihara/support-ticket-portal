"""Visibility, queue filtering and pagination over provider-neutral tickets."""

import asyncio
from dataclasses import dataclass

from backend.application.errors import IntegrationError, PortalError
from backend.application.identity import required_roles
from backend.application.ports import MemberDirectory
from backend.application.presenters.ticket import ticket_to_output
from backend.application.tickets import StatusCatalog, TicketRepository
from backend.domain.models.session import SessionData
from backend.domain.services.ticket_policy import ROLE_SALES, ROLE_SUPPORT

QUEUE_STATUSES = {"対応待ち", "対応中", "クローズ待ち", "New", "In Progress", "Rejected"}


@dataclass
class TicketQueries:
    session: SessionData
    members: MemberDirectory
    tickets: TicketRepository
    statuses: StatusCatalog

    async def list_tickets(self, status: str, responder: bool, limit: int, offset: int) -> dict:
        user_id = self.session.redmine_user_id
        roles = await required_roles(self.members, user_id)
        support = ROLE_SUPPORT in roles
        if responder and not support:
            raise PortalError(403, "サポートロールが必要です")
        if not support and ROLE_SALES not in roles:
            raise PortalError(403, "利用可能なロールがありません")

        status_id = self.statuses.resolve(status) if status and not responder else None
        tickets = await self.tickets.list_tickets(status_id, active_only=responder)
        if responder:
            try:
                support_ids = await self.members.support_ids()
            except IntegrationError:
                support_ids = {user_id}
            tickets = [
                ticket for ticket in tickets
                if ticket.status in QUEUE_STATUSES
                and (ticket.assignee is None or ticket.assignee.id in support_ids)
            ]
        elif not support:
            tickets = [
                ticket for ticket in tickets
                if ticket.author_id == user_id
                or (ticket.assignee is not None and ticket.assignee.id == user_id)
            ]

        limit = max(1, min(limit, 1000))
        offset = max(0, offset)
        page = tickets[offset : offset + limit]
        result = [ticket_to_output(t, include_support_only=support) for t in page]
        if responder:
            responders = await asyncio.gather(*(
                self._responder(ticket.id, support_ids) for ticket in page
            ))
            for item, latest in zip(result, responders):
                item["latest_support_responder"] = latest
        return {
            "tickets": result,
            "pagination": {
                "limit": limit,
                "offset": offset,
                "total_count": len(tickets),
                "has_more": offset + len(page) < len(tickets),
            },
        }

    async def _responder(self, ticket_id: int, support_ids: set[int]) -> dict | None:
        try:
            return await self.tickets.latest_responder(ticket_id, support_ids)
        except (IntegrationError, PortalError):
            return None

    async def detail(self, ticket_id: int) -> dict:
        roles = await required_roles(self.members, self.session.redmine_user_id)
        try:
            names = dict(await self.members.names())
        except IntegrationError:
            names = {}
        names[self.session.redmine_user_id] = self.session.name
        return await self.tickets.detail(
            ticket_id, include_support_only=ROLE_SUPPORT in roles,
            user_names=names, status_names=self.statuses.names,
        )
