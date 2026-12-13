"""Provider-neutral ticket operations and values."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from backend.application.schemas import PriorityOptionOutput
from backend.domain.models.session import SessionData
from backend.domain.models.ticket import Ticket, TrackerKey


class StatusCatalog(Protocol):
    @property
    def names(self) -> dict[int, str]: ...
    def resolve(self, key: str) -> int | None: ...
    async def load(self) -> None: ...
    async def refresh(self, session: SessionData) -> None: ...


@dataclass(frozen=True)
class TicketState:
    tracker: TrackerKey | None = None
    author_id: int | None = None
    assignee_id: int | None = None
    has_unidentified_assignee: bool = False
    status_id: int | None = None
    priority_id: int | None = None


@dataclass(frozen=True)
class TicketChange:
    comment: str | None = None
    status_id: int | None = None
    priority_id: int | None = None
    assignee_id: int | None = None
    unassign: bool = False
    fields: dict[str, Any] | None = None


@dataclass(frozen=True)
class TicketCandidate:
    """Only decode the full ticket after visibility filtering and pagination."""

    status_id: int | None
    author_id: int | None
    assignee_id: int | None
    materialize: Callable[[], Ticket]
    workflow_key: str | None = None
    has_unidentified_assignee: bool = False


@dataclass(frozen=True)
class TicketDetail:
    """Adapters must normalize audit field identifiers to portal field keys."""

    ticket: Ticket
    notes: list[dict]
    audit_log: list[dict]


class TicketRepository(Protocol):
    """Scoped to one authenticated user. Do not share credentials between requests."""

    async def priorities(self) -> list[PriorityOptionOutput]: ...
    async def list_tickets(self, status_id: int | None, *, active_only: bool) -> list[TicketCandidate]: ...
    async def latest_responder(self, ticket_id: int, support_ids: set[int]) -> dict | None: ...
    async def detail(
        self, ticket_id: int, *,
        user_names: dict[int, str], status_names: dict[int, str],
    ) -> TicketDetail: ...
    async def create(
        self, tracker: TrackerKey, subject: str, description: str,
        priority: int | None, fields: dict[str, Any],
    ) -> Ticket: ...
    async def state(self, ticket_id: int) -> TicketState: ...
    async def update(self, ticket_id: int, change: TicketChange) -> None: ...
