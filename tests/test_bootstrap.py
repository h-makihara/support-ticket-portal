"""A portal can run with no Redis, Redmine, or telemetry exporters."""

from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from backend.bootstrap import Providers, create_app
from tests.conftest import FakeSessionStore


class Sessions(FakeSessionStore):
    closed = False

    async def close(self):
        self.closed = True


class Directory:
    async def roles(self, user_id):
        return {"support"}


class Statuses:
    names = {20: "Working"}

    async def load(self):
        pass

    async def refresh(self, session):
        pass


class Memory:
    async def all(self):
        return []

    async def list_tickets(self, status_id, *, active_only):
        return []


@asynccontextmanager
async def memory(session):
    assert session.redmine_user_id == 7
    yield Memory()


def providers():
    sessions = Sessions()

    class Auth:
        async def authenticate(self, username, password):
            return sessions.sessions["test-session"]

    return Providers(
        authenticator=Auth(), sessions=sessions, members=Directory(),
        statuses=Statuses(), faqs=memory, tickets=memory,
    )


def test_app_with_alternate_providers(monkeypatch):
    for key in ("REDMINE_PROJECT_ID", "REDMINE_API_KEY", "REDIS_URL"):
        monkeypatch.delenv(key, raising=False)
    services = providers()
    first, second = create_app(services), create_app(providers())
    assert first.state.statuses is not second.state.statuses
    with TestClient(first, base_url="https://testserver") as client:
        login = client.post("/auth/login", json={"username": "a", "password": "b"})
        assert login.json()["user"]["roles"] == ["support"]
        assert client.get("/tickets").json()["tickets"] == []
        assert client.get("/faqs").json()["faqs"] == []
        assert client.get("/status/options").json() == [{"id": 20, "label": "Working"}]
        assert client.post("/auth/logout").status_code == 200
        assert client.get("/tickets").status_code == 401
    assert services.sessions.closed
    assert not second.state.sessions.closed


def test_startup_failure_closes_sessions():
    services = providers()

    async def fail():
        raise RuntimeError("startup failed")

    services.statuses.load = fail
    with pytest.raises(RuntimeError, match="startup failed"):
        with TestClient(create_app(services)):
            pass
    assert services.sessions.closed
