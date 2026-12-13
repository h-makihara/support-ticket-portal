"""Project-scoped Redmine status mappings and startup fallback."""

import logging

import httpx

from backend.domain.models.session import SessionData
from backend.infrastructure.redmine.client import Redmine

logger = logging.getLogger(__name__)

# Mapping: English filter key (used by frontend) → set of Redmine slug/name matches.
# This is filled dynamically at startup by querying /issue_statuses.json.
_ENGLISH_KEY_MATCHERS: dict[str, set] = {
    "open":        {"new", "open", "新規", "対応待ち"},
    "in_progress": {"in_progress", "in progress", "progress", "進行中", "対応中"},
    "answered": {"resolved", "answered", "回答済", "対応済"},
    "pending_close": {"rejected", "pending_close", "クローズ待ち"},
    "closed":      {"closed", "終了", "クローズ"},
}

# Redmine 6.1 default fallback (when Redmine is not reachable at startup):
_DEFAULT_KEY_FALLBACK: dict[str, int] = {
    "open":        1,   # New
    "in_progress": 2,   # In Progress
    "answered":    3,   # Resolved
    "pending_close": 6,  # Rejected
    "closed":      5,   # Closed
}


def workflow_key(name: str, slug: str = "") -> str | None:
    normalized = name.strip().casefold()
    slug = slug.strip().casefold()
    for key, aliases in _ENGLISH_KEY_MATCHERS.items():
        if slug == key or slug in aliases or normalized in aliases:
            return key
    return None


class RedmineStatuses:
    def __init__(self, connection: Redmine):
        self.connection = connection
        self.names: dict[int, str] = {}
        self._keys: dict[str, int] = {}

    def resolve(self, key: str) -> int | None:
        return self._keys.get(key.casefold())

    async def _fetch(self, key: str, timeout: float) -> None:
        async with self.connection.client(key, timeout=timeout) as client:
            response = await client.get("/issue_statuses.json")
        if response.status_code != 200:
            raise ValueError("Failed to retrieve statuses")
        statuses = response.json()["issue_statuses"]
        if not statuses:
            raise ValueError("Empty status response")
        names, keys = {}, {}
        for status in statuses:
            sid = int(status["id"])
            name = status["name"]
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Missing status name")
            names[sid] = name
            keys[name.strip().casefold()] = sid
            if workflow := workflow_key(name, status.get("slug", "")):
                keys[workflow] = sid
        # Publish only a fully parsed snapshot.
        self.names, self._keys = names, keys

    async def load(self) -> None:
        for attempt in range(1, 4):
            try:
                await self._fetch(self.connection.service_key, 5.0)
                return
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                logger.warning("Failed to fetch statuses (attempt %d/3)", attempt)
        self._keys = _DEFAULT_KEY_FALLBACK.copy()
        self.names = {sid: key for key, sid in self._keys.items()}

    async def refresh(self, session: SessionData) -> None:
        try:
            await self._fetch(session.redmine_api_key, 10.0)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            logger.warning("Keeping cached statuses after failed refresh")
