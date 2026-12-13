"""Translate ticket operations into Redmine Issues API calls."""

import logging
from functools import partial
from typing import Any

import httpx
from opentelemetry import trace

from backend.application.errors import IntegrationError, PortalError
from backend.application.schemas import PriorityOptionOutput
from backend.application.tickets import TicketCandidate, TicketChange, TicketDetail, TicketState
from backend.domain.models.ticket import TRACKER_KEYS_BY_NAME, Ticket, TrackerKey
from backend.infrastructure.redmine.audit import (
    _journals_to_audit, _journals_to_notes, _latest_support_responder,
)
from backend.infrastructure.redmine.client import Redmine
from backend.infrastructure.redmine.fields import (
    CUSTOM_FIELD_DEFINITIONS, _custom_field_audit_metadata, _custom_field_ids,
    _custom_fields_payload, _issue_priorities, _tracker_id,
)
from backend.infrastructure.redmine.mappers import issue_to_ticket, optional_id
from backend.infrastructure.redmine.statuses import workflow_key

logger = logging.getLogger(__name__)


def _check(response: httpx.Response, *expected: int) -> None:
    trace.get_current_span().set_attribute("redmine.status", response.status_code)
    if response.status_code not in expected:
        raise PortalError(response.status_code, response.text)


class RedmineTickets:
    def __init__(self, connection: Redmine, client: httpx.AsyncClient):
        self.connection = connection
        self.client = client

    async def priorities(self) -> list[PriorityOptionOutput]:
        return [
            PriorityOptionOutput(
                id=p["id"], label=p["name"], is_default=bool(p.get("is_default", False))
            )
            for p in await _issue_priorities(self.client)
        ]

    async def list_tickets(self, status_id: int | None, *, active_only: bool) -> list[TicketCandidate]:
        tickets = []
        offset = 0
        while True:
            response = await self.client.get("/issues.json", params={
                "project_id": self.connection.project_id,
                "status_id": "open" if active_only else (status_id if status_id is not None else "*"),
                "limit": 100, "offset": offset,
            })
            _check(response, 200)
            body = response.json()
            issues = body["issues"]
            for issue in issues:
                tracker = issue.get("tracker")
                if not isinstance(tracker, dict) or tracker.get("name") not in TRACKER_KEYS_BY_NAME:
                    logger.warning("Skipping unsupported tracker on issue %s", issue.get("id"))
                    continue
                status = issue.get("status")
                if not isinstance(status, dict):
                    status = {}
                assignee = issue.get("assigned_to")
                assignee_id = optional_id(assignee)
                tickets.append(TicketCandidate(
                    status_id=optional_id(status),
                    workflow_key=workflow_key(str(status.get("name", ""))),
                    has_unidentified_assignee=bool(assignee and assignee_id is None),
                    author_id=optional_id(issue.get("author")),
                    assignee_id=assignee_id,
                    materialize=partial(issue_to_ticket, issue, CUSTOM_FIELD_DEFINITIONS),
                ))
            offset += len(issues)
            if not issues or offset >= int(body.get("total_count", offset)):
                return tickets

    async def _issue(self, ticket_id: int, *, history: bool = False) -> dict:
        response = await self.client.get(
            f"/issues/{ticket_id}.json", params={"include": "journals"} if history else None
        )
        _check(response, 200)
        return response.json()["issue"]

    async def latest_responder(self, ticket_id: int, support_ids: set[int]) -> dict | None:
        try:
            issue = await self._issue(ticket_id, history=True)
            return _latest_support_responder(issue, support_ids)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as exc:
            raise IntegrationError() from exc

    async def detail(
        self, ticket_id: int, *,
        user_names: dict[int, str], status_names: dict[int, str],
    ) -> TicketDetail:
        issue = await self._issue(ticket_id, history=True)
        ticket = issue_to_ticket(issue, CUSTOM_FIELD_DEFINITIONS)
        if ticket.assignee:
            user_names[ticket.assignee.id] = ticket.assignee.name
        try:
            priorities = {p.id: p.label for p in await self.priorities()}
        except (PortalError, httpx.HTTPError, ValueError):
            priorities = {ticket.priority: ticket.priority_name}
        fields = _custom_field_audit_metadata(
            await _custom_field_ids(self.connection), include_support_only=True
        )
        journals = issue.get("journals", [])
        return TicketDetail(
            ticket=ticket,
            audit_log=_journals_to_audit(journals, user_names, status_names, fields, priorities),
            notes=_journals_to_notes(journals),
        )

    async def create(
        self, tracker: TrackerKey, subject: str, description: str,
        priority: int | None, fields: dict[str, Any],
    ) -> Ticket:
        ids = await _custom_field_ids(self.connection)
        issue = {
            "project_id": int(self.connection.project_id),
            "tracker_id": await _tracker_id(self.connection, tracker),
            "subject": subject,
            "description": description,
            "custom_fields": _custom_fields_payload(fields, ids),
        }
        if priority is not None:
            issue["priority_id"] = priority
        response = await self.client.post("/issues.json", json={"issue": issue})
        _check(response, 201)
        return issue_to_ticket(response.json()["issue"], CUSTOM_FIELD_DEFINITIONS)

    async def state(self, ticket_id: int) -> TicketState:
        issue = await self._issue(ticket_id)
        assignee = issue.get("assigned_to")
        assignee_id = optional_id(assignee)
        return TicketState(
            has_unidentified_assignee=bool(assignee and assignee_id is None),
            tracker=TRACKER_KEYS_BY_NAME.get((issue.get("tracker") or {}).get("name")),
            author_id=optional_id(issue.get("author")),
            status_id=optional_id(issue.get("status")),
            priority_id=optional_id(issue.get("priority")),
            assignee_id=assignee_id,
        )

    async def update(self, ticket_id: int, change: TicketChange) -> None:
        values = {
            "notes": change.comment,
            "assigned_to_id": change.assignee_id,
            "status_id": change.status_id,
            "priority_id": change.priority_id,
        }
        issue = {key: value for key, value in values.items() if value is not None}
        if change.unassign:
            # Redmine ignores JSON null when clearing the assignee.
            issue["assigned_to_id"] = ""
        if change.fields is not None:
            ids = await _custom_field_ids(self.connection)
            issue["custom_fields"] = _custom_fields_payload(change.fields, ids)
        response = await self.client.put(f"/issues/{ticket_id}.json", json={"issue": issue})
        _check(response, 200, 204)
