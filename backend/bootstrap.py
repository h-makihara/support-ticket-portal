"""FastAPI factory. Importing this module requires no configured provider."""

import logging
import os
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.application.errors import PortalError
from backend.application.faq import FaqRepository
from backend.application.ports import Authenticator, MemberDirectory, SessionRepository
from backend.application.schemas import HealthOutput
from backend.application.tickets import StatusCatalog, TicketRepository
from backend.domain.models.session import SessionData
from backend.presentation.api.auth import router as auth_router
from backend.presentation.api.errors import internal_server_error
from backend.presentation.api.faq import router as faq_router
from backend.presentation.api.tickets import router as ticket_router

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Providers:
    sessions: SessionRepository
    authenticator: Authenticator
    members: MemberDirectory
    statuses: StatusCatalog
    faqs: Callable[[SessionData], AbstractAsyncContextManager[FaqRepository]]
    tickets: Callable[[SessionData], AbstractAsyncContextManager[TicketRepository]]


def create_app(
    providers: Providers, *, on_shutdown: Callable[[], None] | None = None
) -> FastAPI:
    """Own the supplied session store for this application's lifespan."""
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            await application.state.statuses.load()
            logger.info("Backend started with %d statuses", len(application.state.statuses.names))
            yield
        finally:
            try:
                await application.state.sessions.close()
            finally:
                if on_shutdown is not None:
                    on_shutdown()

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

    app.state.sessions = providers.sessions
    app.state.authenticator = providers.authenticator
    app.state.members = providers.members
    app.state.statuses = providers.statuses
    app.state.faqs = providers.faqs
    app.state.tickets = providers.tickets

    app.include_router(auth_router)
    app.include_router(faq_router)
    app.include_router(ticket_router)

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

    return app
