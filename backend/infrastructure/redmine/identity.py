"""Redmine authentication and project membership adapters."""

from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from backend.application.errors import IntegrationError
from backend.domain.models.session import SessionData
from backend.domain.services.ticket_policy import ROLE_SALES, ROLE_SUPPORT
from backend.infrastructure.redmine.client import Redmine

_ROLE_BY_NAME = {"営業担当者": ROLE_SALES, "サポート担当者": ROLE_SUPPORT}


async def authenticate_with_redmine(base_url: str, username: str, password: str) -> SessionData | None:
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        response = await client.get(
            "/users/current.json",
            auth=httpx.BasicAuth(username, password),
            headers={"Accept": "application/json"},
        )
    if response.status_code in (401, 403):
        return None
    response.raise_for_status()
    user = response.json().get("user", {})
    api_key = user.get("api_key")
    if not api_key:
        raise RuntimeError("Redmine did not return an API key for the authenticated user")
    name = f"{user.get('firstname', '')} {user.get('lastname', '')}".strip() or user.get("login", username)
    return SessionData(
        redmine_user_id=int(user["id"]), username=user.get("login", username), name=name,
        redmine_api_key=api_key, created_at=datetime.now(timezone.utc).isoformat(),
        is_admin=bool(user.get("admin", False)),
    )


@dataclass(frozen=True)
class RedmineAuthenticator:
    base_url: str

    async def authenticate(self, username: str, password: str) -> SessionData | None:
        try:
            return await authenticate_with_redmine(self.base_url, username, password)
        except (httpx.HTTPError, RuntimeError, KeyError, ValueError, TypeError, AttributeError) as exc:
            raise IntegrationError() from exc


@dataclass(frozen=True)
class RedmineMembers:
    connection: Redmine

    async def _pages(self, *, partial_names: bool = False) -> AsyncIterator[list[tuple[int, str, set[str]]]]:
        offset = 0
        try:
            async with self.connection.client(self.connection.service_key) as client:
                while True:
                    response = await client.get(
                        f"/projects/{self.connection.project_id}/memberships.json",
                        params={"limit": 100, "offset": offset},
                    )
                    if response.status_code != 200:
                        if partial_names:
                            return
                        raise IntegrationError()
                    body = response.json()
                    entries = body["memberships"]
                    page = []
                    for entry in entries:
                        user = entry.get("user")
                        if not user:
                            continue
                        roles = {
                            role for item in entry.get("roles", [])
                            if (role := _ROLE_BY_NAME.get(item.get("name")))
                        }
                        page.append((int(user["id"]), user.get("name", ""), roles))
                    offset += len(entries)
                    last_page = not entries or offset >= int(body.get("total_count", offset))
                    yield page
                    if last_page:
                        return
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise IntegrationError() from exc

    async def roles(self, user_id: int) -> set[str]:
        async with aclosing(self._pages()) as pages:
            async for page in pages:
                for uid, _, roles in page:
                    if uid == user_id:
                        return roles
        return set()

    async def support_ids(self) -> set[int]:
        return {
            uid async for page in self._pages()
            for uid, _, roles in page if ROLE_SUPPORT in roles
        }

    async def names(self) -> dict[int, str]:
        return {uid: name async for page in self._pages(partial_names=True) for uid, name, _ in page}
