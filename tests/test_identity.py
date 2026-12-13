"""Replace authentication, session storage and membership independently."""

from dataclasses import replace

import httpx
import pytest
import respx

from backend.app import app
from backend.application.errors import IntegrationError
from backend.presentation.api.auth import get_authenticator, get_members, get_session_store


class OfflineDirectory:
    async def roles(self, user_id):
        raise IntegrationError("private upstream details")


def test_login_uses_injected_authentication_and_directory(client):
    store = app.dependency_overrides[get_session_store]()

    class LocalAuthenticator:
        async def authenticate(self, username, password):
            assert (username, password) == ("alice", " secret ")
            return replace(store.sessions["test-session"], redmine_user_id=42,
                           username=username, redmine_api_key="alice-key")

    app.dependency_overrides[get_authenticator] = LocalAuthenticator
    app.dependency_overrides[get_members] = OfflineDirectory
    response = client.post("/auth/login", json={"username": " alice ", "password": " secret "})
    assert response.status_code == 200
    assert response.json()["user"]["roles"] == []
    assert store.sessions["new-session"].redmine_api_key == "alice-key"
    assert store.sessions["test-session"].redmine_api_key == "user_specific_api_key"
    assert "alice-key" not in response.text
    assert "private" not in response.text
    assert "user_specific_api_key" not in response.text


def test_directory_failure_blocks_writes(client):
    app.dependency_overrides[get_members] = OfflineDirectory
    response = client.patch("/tickets/100/assignee")
    assert response.status_code == 503
    assert response.json() == {"detail": "ユーザーのロールを確認できませんでした"}


async def test_only_display_names_may_use_partial_membership_pages(mock_redmine_api):
    def page(request):
        if request.url.params["offset"] == "0":
            return httpx.Response(200, json={
                "memberships": [{"user": {"id": 12, "name": "First"}}],
                "total_count": 2,
            })
        return httpx.Response(503)

    respx.get("http://test-redmine:3000/projects/99/memberships.json").mock(side_effect=page)
    members = app.state.members
    assert await members.names() == {12: "First"}
    with pytest.raises(IntegrationError):
        await members.roles(7)
    with pytest.raises(IntegrationError):
        await members.support_ids()


def test_audit_does_not_mutate_cached_names(client):
    shared = {42: "Other"}

    class CachedDirectory:
        async def roles(self, user_id):
            return {"support"}

        async def names(self):
            return shared

    app.dependency_overrides[get_members] = CachedDirectory
    assert client.get("/tickets/100").status_code == 200
    assert shared == {42: "Other"}
