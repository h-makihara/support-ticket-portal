"""Unit tests for status-related functionality."""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from backend.app import REDMINE_BASE_URL, app, connection
from backend.infrastructure.redmine.statuses import RedmineStatuses


class TestStatusOptions:
    """テストケース: ステータスオプション取得"""

    def test_status_options_returns_list(self, client: TestClient):
        """正常系: /status/options がリストを返す"""
        resp = client.get("/status/options")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        # Should have at least 4 statuses.
        assert len(data) >= 4

    def test_status_options_has_id_and_label(self, client: TestClient):
        """正常系: ステータスに id と label が含まれる"""
        resp = client.get("/status/options")
        data = resp.json()
        for status in data:
            assert "id" in status
            assert "label" in status


class TestStatusResolution:
    """テストケース: ステータス解決ロジック"""

    def test_resolve_open_status(self, client: TestClient):
        """正常系: open キーが 対応待ち(ID=1) に解決される"""
        # Status cache should be populated by startup event.
        result = app.state.statuses.resolve("open")
        assert result == 1

    def test_resolve_in_progress_status(self, client: TestClient):
        """正常系: in_progress キーが In Progress(ID=2) に解決される"""
        result = app.state.statuses.resolve("in_progress")
        assert result == 2

    def test_resolve_closed_status(self, client: TestClient):
        """正常系: closed キーが クローズ(ID=5) に解決される"""
        result = app.state.statuses.resolve("closed")
        assert result == 5

    def test_resolve_unknown_status_returns_none(self, client: TestClient):
        """正常系: 未知のキーは None を返す"""
        result = app.state.statuses.resolve("unknown_key_12345")
        assert result is None


@pytest.mark.asyncio
async def test_empty_status_response_uses_default_fallback():
    """起動中の空レスポンスでも必須ステータスを解決できる。"""
    statuses = RedmineStatuses(connection)
    with respx.mock:
        route = respx.get(f"{REDMINE_BASE_URL}/issue_statuses.json").mock(
            return_value=httpx.Response(200, json={"issue_statuses": []})
        )
        await statuses.load()
    assert route.call_count == 3
    assert statuses.resolve("in_progress") == 2


def test_incomplete_refresh_keeps_workflow_keys(client):
    respx.get(f"{REDMINE_BASE_URL}/issue_statuses.json").mock(
        return_value=httpx.Response(200, json={
            "issue_statuses": [{"id": 1}, {"id": 2, "name": "対応中"}],
        })
    )
    assert client.get("/status/options").status_code == 200
    assert app.state.statuses.resolve("open") == 1
    assert app.state.statuses.resolve("answered") == 3
