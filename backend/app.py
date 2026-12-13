"""FastAPI wrapper around Redmine for MVP ticket portal."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from backend.auth import SessionData, SessionStore
from backend.application.errors import PortalError
from backend.application.schemas import (
    AddCommentInput as AddCommentRequest,
    CreateTicketInput as CreateTicketRequest,
    FaqWriteInput as FaqWriteRequest,
    HealthOutput,
    LoginInput as LoginRequest,
    UpdateCustomFieldsInput as UpdateCustomFieldsRequest,
    UpdatePriorityInput as UpdatePriorityRequest,
    UpdateStatusInput as UpdateStatusRequest,
)
from backend.infrastructure.redmine.client import Redmine
from backend.infrastructure.redmine.faq import WikiFaqs
from backend.infrastructure.redmine.identity import RedmineAuthenticator, RedmineMembers
from backend.infrastructure.redmine.statuses import RedmineStatuses
from backend.infrastructure.redmine.tickets import RedmineTickets
from backend.presentation.api.auth import get_session_store, require_session, router as auth_router
from backend.presentation.api.faq import router as faq_router
from backend.presentation.api.tickets import router as ticket_router
from backend.presentation.api.errors import internal_server_error

logger = logging.getLogger(__name__)


# Keep DEBUG records available to the local Collector. The Collector applies the
# environment-wide INFO threshold and owns the attribute-based DEBUG exception.
LOG_LEVEL = os.getenv("LOG_LEVEL", "DEBUG").upper()
logging.getLogger().setLevel(getattr(logging, LOG_LEVEL, logging.DEBUG))


class _ExcludeOpenTelemetryInternalLogs(logging.Filter):
    """Prevent exporter failures from recursively exporting themselves."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not record.name.startswith("opentelemetry")


@asynccontextmanager
async def lifespan(application: FastAPI):
    await application.state.statuses.load()
    logger.info(
        "Backend started for Redmine project %s with %d status mappings",
        REDMINE_PROJECT_ID,
        len(application.state.statuses.names),
    )
    yield
    await application.state.sessions.close()
    if logger_provider is not None:
        logger_provider.shutdown()
    if tracer_provider is not None:
        tracer_provider.shutdown()


# ── OpenTelemetry setup ─────────────────────────────────────────────

OTEL_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
OTEL_ENDPOINT = OTEL_ENDPOINT.rstrip("/")
OTEL_DISABLED = os.getenv("OTEL_SDK_DISABLED", "false").lower() in ("1", "true", "yes")

resource = Resource.create({
    "service.name": "ticket-portal-backend",
    "service.version": "0.4.0",
})

tracer_provider: Optional[TracerProvider] = None
logger_provider: Optional[LoggerProvider] = None

if not OTEL_DISABLED:
    tracer_provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(tracer_provider)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{OTEL_ENDPOINT}/v1/traces"))
    )

    logger_provider = LoggerProvider(resource=resource)
    set_logger_provider(logger_provider)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{OTEL_ENDPOINT}/v1/logs"))
    )
    otel_log_handler = LoggingHandler(
        level=logging.DEBUG, logger_provider=logger_provider
    )
    otel_log_handler.addFilter(_ExcludeOpenTelemetryInternalLogs())
    logging.getLogger().addHandler(otel_log_handler)

tracer = trace.get_tracer("ticket-portal")

# ── App ─────────────────────────────────────────────────────────────

app = FastAPI(
    title="Redmine Ticket Portal API",
    version="0.4.0",
    description=(
        "社内問い合わせポータルの公開API。認証、チケット、FAQのINPUT/OUTPUTを"
        "OpenAPIスキーマとして提供します。"
    ),
    lifespan=lifespan,
    openapi_tags=[
        {"name": "Authentication", "description": "Redmine委譲認証とセッション"},
        {"name": "Tickets", "description": "問い合わせチケットのユースケース"},
        {"name": "FAQs", "description": "FAQの検索・管理"},
        {"name": "Metadata", "description": "ステータス・優先度の選択肢"},
        {"name": "Operations", "description": "運用監視"},
    ],
)

# CORS - explicit origins (no "*" + credentials=True conflict)
cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:3001").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# FastAPI auto-instrumentation (covers route handlers, DB spans etc.)
FastAPIInstrumentor.instrument_app(app)

# httpx auto-instrumentation (covers outgoing Redmine requests)
HTTPXClientInstrumentor().instrument()

# Configuration
REDMINE_BASE_URL = os.getenv("REDMINE_BASE_URL", "http://redmine:3000")
REDMINE_API_KEY = os.getenv("REDMINE_API_KEY", "")
REDMINE_PROJECT_ID = os.getenv("REDMINE_PROJECT_ID", "")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

if not REDMINE_API_KEY:
    raise RuntimeError("REDMINE_API_KEY must be set")
if not REDMINE_PROJECT_ID:
    raise RuntimeError("REDMINE_PROJECT_ID must be set")

connection = Redmine(REDMINE_BASE_URL, REDMINE_PROJECT_ID, REDMINE_API_KEY)
app.state.sessions = SessionStore(REDIS_URL)
app.state.authenticator = RedmineAuthenticator(REDMINE_BASE_URL)
app.state.members = RedmineMembers(connection)


@asynccontextmanager
async def wiki_repository(session: SessionData):
    async with connection.client(session.redmine_api_key) as client:
        yield WikiFaqs(client, connection.project_id)


@asynccontextmanager
async def ticket_repository(session: SessionData):
    async with connection.client(session.redmine_api_key) as client:
        yield RedmineTickets(connection, client)


app.state.statuses = RedmineStatuses(connection)
app.state.tickets = ticket_repository
app.include_router(ticket_router)
app.state.faqs = wiki_repository
app.include_router(auth_router)
app.include_router(faq_router)


@app.exception_handler(PortalError)
async def portal_error_handler(request: Request, exc: PortalError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/health", response_model=HealthOutput, tags=["Operations"])
async def health_check():
    """Return a minimal liveness response without exposing configuration."""
    return {"status": "healthy"}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Log unexpected failures while returning a stable public response."""
    logger.exception("Unhandled exception at %s", request.url.path, exc_info=exc)
    return internal_server_error()
