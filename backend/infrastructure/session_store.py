"""Redis-backed session adapter."""

import json
import secrets
from dataclasses import asdict

from redis.asyncio import Redis

from backend.domain.models.session import SESSION_TTL_SECONDS, SessionData


class SessionStore:
    def __init__(self, redis_url: str, prefix: str = "session:") -> None:
        self.redis = Redis.from_url(redis_url, decode_responses=True)
        self.prefix = prefix

    def _key(self, session_id: str) -> str:
        return f"{self.prefix}{session_id}"

    async def create(self, data: SessionData) -> str:
        session_id = secrets.token_urlsafe(32)
        await self.redis.set(self._key(session_id), json.dumps(asdict(data)), ex=SESSION_TTL_SECONDS)
        return session_id

    async def get(self, session_id: str) -> SessionData | None:
        raw = await self.redis.get(self._key(session_id))
        if raw is None:
            return None
        try:
            return SessionData(**json.loads(raw))
        except (TypeError, ValueError, json.JSONDecodeError):
            await self.delete(session_id)
            return None

    async def delete(self, session_id: str) -> None:
        await self.redis.delete(self._key(session_id))

    async def close(self) -> None:
        await self.redis.aclose()
