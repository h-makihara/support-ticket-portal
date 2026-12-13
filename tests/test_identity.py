"""Replace authentication, session storage and membership independently."""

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
            return store.sessions["test-session"]

    app.dependency_overrides[get_authenticator] = LocalAuthenticator
    app.dependency_overrides[get_members] = OfflineDirectory
    response = client.post("/auth/login", json={"username": " alice ", "password": " secret "})
    assert response.status_code == 200
    assert response.json()["user"]["roles"] == []
    assert store.sessions["new-session"] == store.sessions["test-session"]
    assert "private" not in response.text
    assert "user_specific_api_key" not in response.text


def test_directory_failure_blocks_writes(client):
    app.dependency_overrides[get_members] = OfflineDirectory
    response = client.patch("/tickets/100/assignee")
    assert response.status_code == 503
    assert response.json() == {"detail": "ユーザーのロールを確認できませんでした"}
