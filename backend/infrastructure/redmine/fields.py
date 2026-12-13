"""Redmine-specific field identifiers and metadata lookups."""

import logging
from typing import Any, Dict, List

import httpx

from backend.application.errors import PortalError
from backend.domain.models.ticket import TRACKER_NAMES, TrackerKey
from backend.infrastructure.redmine.client import Redmine

logger = logging.getLogger(__name__)

CUSTOM_FIELD_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "customer_id": {"name": "顧客ID", "label": "顧客ID", "boolean": False, "support_only": False},
    "report_delivered": {"name": "報告書渡し済み", "label": "報告書を渡した", "boolean": True, "support_only": True},
    "schedule_assigned": {"name": "予定・担当者アサイン済み", "label": "予定・担当者をアサインした", "boolean": True, "support_only": True},
    "visit_mode": {"name": "同行方法", "label": "同行方法", "boolean": False, "support_only": False},
    "preferred_start_at_1": {"name": "開始希望日時 第一希望", "label": "開始希望日時 第一希望", "boolean": False, "support_only": False},
    "preferred_start_at_2": {"name": "開始希望日時 第二希望", "label": "開始希望日時 第二希望", "boolean": False, "support_only": False},
    "meeting_duration_minutes": {"name": "予定会議時間", "label": "予定会議時間", "boolean": False, "integer": True, "support_only": False},
}


async def _issue_priorities(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    response = await client.get("/enumerations/issue_priorities.json")
    if response.status_code != 200:
        raise PortalError(status_code=503, detail="優先度設定を取得できません")
    priorities = response.json().get("issue_priorities", [])
    if not priorities:
        raise PortalError(status_code=503, detail="優先度設定がありません")
    try:
        return [
            {
                **priority,
                "id": int(priority["id"]),
                "name": str(priority.get("name", "")),
            }
            for priority in priorities
        ]
    except (KeyError, TypeError, ValueError):
        raise PortalError(
            status_code=503, detail="優先度設定の形式が不正です"
        ) from None


async def _custom_field_ids(connection: Redmine) -> Dict[str, int]:
    """Resolve configured issue custom fields by name using the service API key."""
    async with connection.client(connection.service_key) as client:
        response = await client.get("/custom_fields.json")
    if response.status_code != 200:
        raise PortalError(status_code=503, detail="カスタムフィールド設定を取得できませんでした")
    fields = response.json().get("custom_fields", [])
    ids_by_name = {
        field.get("name"): int(field["id"])
        for field in fields
        if field.get("id") is not None
    }
    missing = [
        definition["name"]
        for definition in CUSTOM_FIELD_DEFINITIONS.values()
        if definition["name"] not in ids_by_name
    ]
    if missing:
        raise PortalError(
            status_code=503,
            detail=f"カスタムフィールドが設定されていません: {', '.join(missing)}",
        )
    return {
        key: ids_by_name[definition["name"]]
        for key, definition in CUSTOM_FIELD_DEFINITIONS.items()
    }


async def _tracker_id(connection: Redmine, tracker: TrackerKey) -> int:
    expected_name = TRACKER_NAMES[tracker]
    try:
        async with connection.client(connection.service_key) as client:
            response = await client.get("/trackers.json")
    except httpx.HTTPError as exc:
        logger.warning("Failed to retrieve Redmine tracker configuration: %s", exc)
        raise PortalError(status_code=503, detail="トラッカー設定を取得できません") from None
    if response.status_code != 200:
        raise PortalError(status_code=503, detail="トラッカー設定を取得できませんでした")
    try:
        body = response.json()
        tracker_items = body["trackers"]
        if not isinstance(tracker_items, list):
            raise TypeError("trackers must be a list")
    except (KeyError, TypeError, ValueError):
        raise PortalError(status_code=503, detail="トラッカー設定の応答が不正です") from None
    match = next(
        (item for item in tracker_items
         if isinstance(item, dict) and item.get("name") == expected_name),
        None,
    )
    if match is None:
        raise PortalError(status_code=503, detail=f"トラッカーが設定されていません: {expected_name}")
    tracker_id = match.get("id")
    if not isinstance(tracker_id, int) or isinstance(tracker_id, bool) or tracker_id <= 0:
        raise PortalError(
            status_code=503,
            detail=f"トラッカー設定のIDが不正です: {expected_name}",
        )
    return tracker_id


def _custom_fields_payload(values: Dict[str, Any], ids: Dict[str, int]) -> List[Dict[str, Any]]:
    payload = []
    for key, value in values.items():
        definition = CUSTOM_FIELD_DEFINITIONS[key]
        redmine_value = ("1" if value else "0") if definition["boolean"] else str(value or "")
        payload.append({"id": ids[key], "value": redmine_value})
    return payload


def _custom_field_audit_metadata(
    ids: Dict[str, int], include_support_only: bool
) -> Dict[int, Dict[str, Any]]:
    return {
        field_id: {
            "key": key,
            "label": definition["label"],
            "boolean": definition["boolean"],
            "hidden": definition["support_only"] and not include_support_only,
        }
        for key, field_id in ids.items()
        for definition in [CUSTOM_FIELD_DEFINITIONS[key]]
    }
