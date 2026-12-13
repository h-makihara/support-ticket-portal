"""Cookie and dependency bindings for the authentication API."""

import os

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response

from backend.application.identity import session_user, sign_in
from backend.application.ports import Authenticator, MemberDirectory, SessionRepository
from backend.application.schemas import AuthSessionOutput, DetailOutput, LoginInput
from backend.domain.models.session import SESSION_TTL_SECONDS, SessionData

router = APIRouter()
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_id")
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "true").lower() in ("1", "true", "yes")


def get_session_store(request: Request) -> SessionRepository:
    return request.app.state.sessions


def get_members(request: Request) -> MemberDirectory:
    return request.app.state.members


def get_authenticator(request: Request) -> Authenticator:
    return request.app.state.authenticator


async def require_session(
    session_id: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    store: SessionRepository = Depends(get_session_store),
) -> SessionData:
    session = await store.get(session_id) if session_id else None
    if session is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return session


@router.post("/auth/login", response_model=AuthSessionOutput, tags=["Authentication"])
async def login(
    credentials: LoginInput,
    response: Response,
    store: SessionRepository = Depends(get_session_store),
    authenticator: Authenticator = Depends(get_authenticator),
    members: MemberDirectory = Depends(get_members),
):
    session_id, session = await sign_in(
        credentials.username, credentials.password, authenticator, store
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return {"authenticated": True, "user": await session_user(session, members)}


@router.get("/auth/session", response_model=AuthSessionOutput, tags=["Authentication"])
async def current_session(
    session: SessionData = Depends(require_session),
    members: MemberDirectory = Depends(get_members),
):
    return {"authenticated": True, "user": await session_user(session, members)}


@router.post("/auth/logout", response_model=DetailOutput, tags=["Authentication"])
async def logout(
    response: Response,
    session_id: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    store: SessionRepository = Depends(get_session_store),
):
    if session_id:
        await store.delete(session_id)
    response.delete_cookie(
        SESSION_COOKIE_NAME, path="/", httponly=True, secure=SESSION_COOKIE_SECURE, samesite="lax"
    )
    return {"detail": "Logged out"}
