"""FastAPI bindings for ticket queries, commands and metadata."""

from fastapi import APIRouter, Depends, Request
from opentelemetry import trace

from backend.application.ports import MemberDirectory
from backend.application.schemas import (
    AddCommentInput, CreateTicketInput, DetailOutput, OptionOutput, PriorityOptionOutput,
    TicketListOutput, TicketOutput, UpdateCustomFieldsInput, UpdatePriorityInput, UpdateStatusInput,
)
from backend.application.ticket_commands import TicketCommands
from backend.application.ticket_queries import TicketQueries
from backend.application.tickets import StatusCatalog, TicketRepository
from backend.domain.models.session import SessionData
from backend.presentation.api.auth import get_members, require_session

router = APIRouter()
tracer = trace.get_tracer("ticket-portal")


def get_statuses(request: Request) -> StatusCatalog:
    return request.app.state.statuses


async def get_tickets(request: Request, session: SessionData = Depends(require_session)):
    async with request.app.state.tickets(session) as tickets:
        yield tickets


def queries(
    session: SessionData = Depends(require_session),
    members: MemberDirectory = Depends(get_members),
    tickets: TicketRepository = Depends(get_tickets),
    statuses: StatusCatalog = Depends(get_statuses),
) -> TicketQueries:
    return TicketQueries(session, members, tickets, statuses)


def commands(
    session: SessionData = Depends(require_session),
    members: MemberDirectory = Depends(get_members),
    tickets: TicketRepository = Depends(get_tickets),
    statuses: StatusCatalog = Depends(get_statuses),
) -> TicketCommands:
    return TicketCommands(session, members, tickets, statuses)


@router.get("/priority/options", response_model=list[PriorityOptionOutput], tags=["Metadata"])
async def priority_options(tickets: TicketRepository = Depends(get_tickets)):
    return await tickets.priorities()


@router.get("/status/options", response_model=list[OptionOutput], tags=["Metadata"])
async def status_options(
    session: SessionData = Depends(require_session), statuses: StatusCatalog = Depends(get_statuses)
):
    """Return all Redmine issue statuses for frontend dropdowns."""
    await statuses.refresh(session)
    return [{"id": sid, "label": name} for sid, name in sorted(statuses.names.items())]


@router.post("/tickets", response_model=TicketOutput, response_model_exclude_unset=True, tags=["Tickets"])
async def create_ticket(ticket_data: CreateTicketInput, service: TicketCommands = Depends(commands)):
    with tracer.start_as_current_span("create_ticket"):
        return await service.create(ticket_data)


@router.get("/tickets", response_model=TicketListOutput, response_model_exclude_unset=True, tags=["Tickets"])
async def list_tickets(request: Request, service: TicketQueries = Depends(queries)):
    params = request.query_params
    try:
        limit = int(params.get("limit", "100"))
        offset = int(params.get("offset", "0"))
    except ValueError:
        limit, offset = 100, 0
    with tracer.start_as_current_span("list_tickets") as span:
        status = params.get("status", "")
        if status:
            span.set_attribute("filter.status", status)
        result = await service.list_tickets(status, params.get("view") == "responder", limit, offset)
        span.set_attribute("result.count", len(result["tickets"]))
        return result


@router.get(
    "/tickets/{ticket_id}", response_model=TicketOutput,
    response_model_exclude_unset=True, tags=["Tickets"],
)
async def get_ticket(ticket_id: int, service: TicketQueries = Depends(queries)):
    with tracer.start_as_current_span("get_ticket", attributes={"ticket.id": ticket_id}):
        return await service.detail(ticket_id)


@router.patch("/tickets/{ticket_id}/custom-fields", response_model=DetailOutput, tags=["Tickets"])
async def update_custom_fields(
    ticket_id: int, field_data: UpdateCustomFieldsInput, service: TicketCommands = Depends(commands)
):
    await service.update_fields(ticket_id, field_data)
    return {"detail": "Custom fields updated"}


@router.post("/tickets/{ticket_id}/comments", response_model=DetailOutput, tags=["Tickets"])
async def add_comment(
    ticket_id: int, comment_data: AddCommentInput, service: TicketCommands = Depends(commands)
):
    with tracer.start_as_current_span("add_comment", attributes={"ticket.id": ticket_id}):
        await service.comment(ticket_id, comment_data.body)
        return {"detail": "Comment added"}


@router.post("/tickets/{ticket_id}/answer", response_model=DetailOutput, tags=["Tickets"])
async def answer_ticket(
    ticket_id: int, comment_data: AddCommentInput, service: TicketCommands = Depends(commands)
):
    """Add an answer and return the ticket to the user who created it."""
    with tracer.start_as_current_span("answer_ticket", attributes={"ticket.id": ticket_id}):
        await service.comment(ticket_id, comment_data.body, answer=True)
        return {"detail": "Answer added; ticket assigned to author and marked answered"}


@router.patch("/tickets/{ticket_id}/assignee", response_model=DetailOutput, tags=["Tickets"])
async def claim_ticket(ticket_id: int, service: TicketCommands = Depends(commands)):
    """Assign a ticket to the currently signed-in Redmine user."""
    with tracer.start_as_current_span("claim_ticket", attributes={"ticket.id": ticket_id}):
        await service.claim(ticket_id)
        return {"detail": "Assignee and status updated"}


@router.patch("/tickets/{ticket_id}/status", response_model=DetailOutput, tags=["Tickets"])
async def update_status(
    ticket_id: int, status_data: UpdateStatusInput, service: TicketCommands = Depends(commands)
):
    with tracer.start_as_current_span("update_status", attributes={"ticket.id": ticket_id}) as span:
        span.set_attribute("new.status_id", status_data.status_id)
        await service.set_status(ticket_id, status_data.status_id)
        return {"detail": "Status updated"}


@router.patch("/tickets/{ticket_id}/priority", response_model=DetailOutput, tags=["Tickets"])
async def update_priority(
    ticket_id: int, priority_data: UpdatePriorityInput, service: TicketCommands = Depends(commands)
):
    await service.set_priority(ticket_id, priority_data.priority_id)
    return {"detail": "Priority updated"}
