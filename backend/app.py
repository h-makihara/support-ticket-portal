"""Default ASGI entry point and backwards-compatible public imports."""

import os
from contextlib import asynccontextmanager

from backend.auth import SessionData, SessionStore
from backend.application.schemas import (
    AddCommentInput as AddCommentRequest,
    CreateTicketInput as CreateTicketRequest,
    FaqWriteInput as FaqWriteRequest,
    LoginInput as LoginRequest,
    UpdateCustomFieldsInput as UpdateCustomFieldsRequest,
    UpdatePriorityInput as UpdatePriorityRequest,
    UpdateStatusInput as UpdateStatusRequest,
)
from backend.bootstrap import Providers, create_app
from backend.infrastructure import telemetry
from backend.infrastructure.redmine.client import Redmine
from backend.infrastructure.redmine.faq import WikiFaqs
from backend.infrastructure.redmine.identity import RedmineAuthenticator, RedmineMembers
from backend.infrastructure.redmine.statuses import RedmineStatuses
from backend.infrastructure.redmine.tickets import RedmineTickets
from backend.presentation.api.auth import get_session_store, require_session

REDMINE_BASE_URL = os.getenv("REDMINE_BASE_URL", "http://redmine:3000")
REDMINE_API_KEY = os.getenv("REDMINE_API_KEY", "")
REDMINE_PROJECT_ID = os.getenv("REDMINE_PROJECT_ID", "")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

if not REDMINE_API_KEY:
    raise RuntimeError("REDMINE_API_KEY must be set")
if not REDMINE_PROJECT_ID:
    raise RuntimeError("REDMINE_PROJECT_ID must be set")

connection = Redmine(REDMINE_BASE_URL, REDMINE_PROJECT_ID, REDMINE_API_KEY)


@asynccontextmanager
async def wiki_repository(session: SessionData):
    async with connection.client(session.redmine_api_key) as client:
        yield WikiFaqs(client, connection.project_id)


@asynccontextmanager
async def ticket_repository(session: SessionData):
    async with connection.client(session.redmine_api_key) as client:
        yield RedmineTickets(connection, client)


providers = Providers(
    sessions=SessionStore(REDIS_URL),
    authenticator=RedmineAuthenticator(REDMINE_BASE_URL),
    members=RedmineMembers(connection),
    statuses=RedmineStatuses(connection),
    faqs=wiki_repository,
    tickets=ticket_repository,
)
app = create_app(providers, on_shutdown=telemetry.shutdown)
telemetry.instrument(app)
