"""Authentication and authorization independent of HTTP and session storage."""

from backend.application.errors import IntegrationError, PortalError
from backend.application.ports import Authenticator, MemberDirectory, SessionRepository
from backend.domain.models.session import SessionData
from backend.domain.services.ticket_policy import ROLE_ADMIN, ROLE_SUPPORT


async def sign_in(
    username: str, password: str, authenticator: Authenticator, store: SessionRepository
) -> tuple[str, SessionData]:
    username = username.strip()
    if not username or not password:
        raise PortalError(422, "Username and password are required")
    try:
        session = await authenticator.authenticate(username, password)
    except IntegrationError:
        session = None
    if session is None:
        raise PortalError(401, "Invalid username or password")
    return await store.create(session), session


async def session_user(session: SessionData, members: MemberDirectory) -> dict:
    if session.is_admin:
        roles = {ROLE_ADMIN}
    else:
        try:
            roles = await members.roles(session.redmine_user_id)
        except IntegrationError:
            roles = set()
    return {
        "id": session.redmine_user_id,
        "username": session.username,
        "name": session.name,
        "roles": sorted(roles),
    }


async def required_roles(members: MemberDirectory, user_id: int) -> set[str]:
    try:
        return await members.roles(user_id)
    except IntegrationError:
        raise PortalError(503, "ユーザーのロールを確認できませんでした") from None


async def require_support(members: MemberDirectory, user_id: int) -> None:
    if ROLE_SUPPORT not in await required_roles(members, user_id):
        raise PortalError(403, "サポートロールが必要です")
