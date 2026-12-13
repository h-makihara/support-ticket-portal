"""Ticket creation, permissions, workflow transitions and read-back checks."""

import logging
from dataclasses import dataclass

from backend.application.errors import PortalError
from backend.application.identity import require_support, required_roles
from backend.application.ports import MemberDirectory
from backend.application.presenters.ticket import ticket_to_output
from backend.application.schemas import CreateTicketInput, UpdateCustomFieldsInput
from backend.application.tickets import StatusCatalog, TicketChange, TicketRepository, TicketState
from backend.domain.models.session import SessionData
from backend.domain.models.ticket import TRACKER_NAMES
from backend.domain.services.ticket_policy import AUTHOR_REASSIGNMENT_FIELDS, ROLE_SUPPORT

logger = logging.getLogger(__name__)

SCHEDULE_FIELDS = {"preferred_start_at_1", "preferred_start_at_2", "meeting_duration_minutes"}
FIELD_TRACKERS = {
    "report_delivered": "report",
    "schedule_assigned": "customer_visit",
    "visit_mode": "customer_visit",
    **{key: "customer_visit" for key in SCHEDULE_FIELDS},
}


def _author(state: TicketState) -> int:
    if state.author_id is None:
        raise PortalError(409, "チケットの起票者を取得できませんでした")
    return state.author_id


@dataclass
class TicketCommands:
    session: SessionData
    members: MemberDirectory
    tickets: TicketRepository
    statuses: StatusCatalog

    def _required_status(self, key: str, label: str) -> int:
        status_id = self.statuses.resolve(key)
        if status_id is None:
            raise PortalError(503, f"{label}ステータスが設定されていません")
        return status_id

    async def create(self, data: CreateTicketInput) -> dict:
        subject, description = data.subject.strip(), data.description.strip()
        if not subject or not description:
            raise PortalError(422, "subject and description are required")
        visit = data.tracker == "customer_visit"
        if visit and data.visit_mode is None:
            raise PortalError(422, "客先同行では同行方法を選択してください")
        if not visit and data.visit_mode is not None:
            raise PortalError(422, "同行方法は客先同行でのみ指定できます")
        schedule = data.model_dump(include=SCHEDULE_FIELDS, exclude_none=True)
        if not visit and schedule:
            raise PortalError(422, "訪問希望情報は客先同行でのみ指定できます")

        roles = await required_roles(self.members, self.session.redmine_user_id)
        support = ROLE_SUPPORT in roles
        fields = {"customer_id": data.customer_id.strip()}
        if support and data.tracker == "report":
            fields["report_delivered"] = data.report_delivered
        if visit:
            if support:
                fields["schedule_assigned"] = data.schedule_assigned
            fields["visit_mode"] = data.visit_mode
            fields.update(schedule)
        ticket = await self.tickets.create(data.tracker, subject, description, data.priority, fields)
        logger.info("Created ticket %s", ticket.id)
        return ticket_to_output(ticket, include_support_only=support)

    async def update_fields(self, ticket_id: int, data: UpdateCustomFieldsInput) -> None:
        values = data.model_dump(exclude_unset=True)
        if not values:
            raise PortalError(422, "更新するカスタムフィールドがありません")
        if "visit_mode" in values and values["visit_mode"] is None:
            raise PortalError(422, "同行方法は必須です")
        roles = await required_roles(self.members, self.session.redmine_user_id)
        if ROLE_SUPPORT not in roles and values.keys() - {"customer_id"}:
            raise PortalError(403, "サポートロールが必要です")
        if "customer_id" in values:
            values["customer_id"] = (values["customer_id"] or "").strip()

        change = TicketChange(fields=values)
        if FIELD_TRACKERS.keys() & values.keys():
            current = await self.tickets.state(ticket_id)
            for key, tracker in FIELD_TRACKERS.items():
                if key in values and current.tracker != tracker:
                    raise PortalError(422, f"{key} は{TRACKER_NAMES[tracker]}トラッカーでのみ更新できます")
            if any(values.get(key) is True for key in AUTHOR_REASSIGNMENT_FIELDS):
                change = TicketChange(
                    fields=values, assignee_id=_author(current),
                    status_id=self._required_status("answered", "対応済"),
                )
        await self.tickets.update(ticket_id, change)

    async def comment(self, ticket_id: int, body: str, *, answer: bool = False) -> None:
        body = body.strip()
        if not body:
            raise PortalError(422, "body is required")
        change = TicketChange(comment=body)
        if answer:
            await require_support(self.members, self.session.redmine_user_id)
            status_id = self._required_status("answered", "対応済")
            author_id = _author(await self.tickets.state(ticket_id))
            change = TicketChange(comment=body, assignee_id=author_id, status_id=status_id)
        await self.tickets.update(ticket_id, change)

    async def claim(self, ticket_id: int) -> None:
        user_id = self.session.redmine_user_id
        await require_support(self.members, user_id)
        status_id = self._required_status("in_progress", "対応中")
        await self.tickets.update(ticket_id, TicketChange(assignee_id=user_id, status_id=status_id))
        current = await self.tickets.state(ticket_id)
        if current.status_id != status_id or current.assignee_id != user_id:
            raise PortalError(409, "担当者または対応中ステータスを反映できませんでした")

    async def set_status(self, ticket_id: int, status_id: int) -> None:
        if not status_id:
            raise PortalError(422, "status_id is required")
        if self.statuses.names and status_id not in self.statuses.names:
            raise PortalError(400, f"Unknown status ID: {status_id}")
        unassign = status_id == self.statuses.resolve("open")
        await self.tickets.update(ticket_id, TicketChange(status_id=status_id, unassign=unassign))
        current = await self.tickets.state(ticket_id)
        if current.status_id != status_id:
            raise PortalError(409, "このステータスへの変更は現在のワークフローでは許可されていません")
        if unassign and (current.assignee_id is not None or current.has_unidentified_assignee):
            raise PortalError(409, "担当者の解除を反映できませんでした")

    async def set_priority(self, ticket_id: int, priority_id: int) -> None:
        if priority_id not in {item.id for item in await self.tickets.priorities()}:
            raise PortalError(400, "無効な優先度です")
        await self.tickets.update(ticket_id, TicketChange(priority_id=priority_id))
        if (await self.tickets.state(ticket_id)).priority_id != priority_id:
            raise PortalError(409, "優先度を反映できませんでした")
