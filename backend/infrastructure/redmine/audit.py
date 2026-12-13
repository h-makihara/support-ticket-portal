"""Translate Redmine journals into notes, audit entries, and responder history."""

from typing import Any, Dict, List, Optional

from backend.infrastructure.redmine.mappers import redmine_bool


def _latest_support_responder(
    issue: Dict[str, Any], support_user_ids: set[int]
) -> Optional[Dict[str, Any]]:
    """Return the support user who most recently acted in the issue journal."""
    support_journals = []
    for journal in issue.get("journals", []):
        user = journal.get("user")
        if not isinstance(user, dict) or "id" not in user:
            continue
        try:
            user_id = int(user["id"])
        except (TypeError, ValueError):
            continue
        if user_id in support_user_ids:
            support_journals.append((journal.get("created_on", ""), user_id, user))

    if not support_journals:
        return None
    _, user_id, user = max(support_journals, key=lambda entry: entry[0])
    return {"id": user_id, "name": user.get("name", "")}


def _journals_to_notes(journals: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Convert Redmine journals to our notes format."""
    notes: List[Dict[str, str]] = []
    for j in journals:
        body = j.get("notes", "")
        if not body:
            continue  # skip journal entries without text (only status/field changes)
        author_obj = j.get("user")
        author_name = ""
        if isinstance(author_obj, dict):
            author_name = author_obj.get("name", "")
        elif isinstance(author_obj, str):
            author_name = author_obj
        notes.append({
            "body": body,
            "author": author_name,
            "created_on": j.get("created_on", ""),
        })
    return notes


# Field name mapping for audit log display.
_FIELD_NAME_MAP: Dict[str, str] = {
    "tracker": "トラッカー",
    "status": "ステータス",
    "priority": "優先度",
    "category": "カテゴリ",
    "assigned_to": "担当者",
    "subject": "件名",
    "description": "説明",
    "done_ratio": "進捗率",
    "estimated_hours": "見積もり時間",
    "spent_hours": "実費時間",
    "due_date": "期日",
}


def _field_display_name(field: str) -> str:
    """Map Redmine field name to display label."""
    # Remove trailing _id for user-friendly names.
    clean = field.removesuffix("_id")
    return _FIELD_NAME_MAP.get(clean, field)


def _journals_to_audit(
    journals: List[Dict[str, Any]],
    user_names: Optional[Dict[int, str]] = None,
    status_names: Optional[Dict[int, str]] = None,
    custom_fields: Optional[Dict[int, Dict[str, Any]]] = None,
    priority_names: Optional[Dict[int, str]] = None,
) -> List[Dict[str, Any]]:
    """Convert Redmine journals to audit log entries.

    Each journal entry becomes a dict with:
      type  : "comment" | "change" | "both"
      author: user name
      created_on: timestamp
      comment: text (if any)
      changes: list of field change dicts (if any)
    """
    entries: List[Dict[str, Any]] = []
    user_names = user_names or {}
    status_names = status_names or {}
    custom_fields = custom_fields or {}
    priority_names = priority_names or {}

    def custom_field_definition(detail: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if detail.get("property") != "cf":
            return None
        try:
            return custom_fields.get(int(detail.get("name") or detail.get("prop_key", "")))
        except (TypeError, ValueError):
            return None

    def change_dict(detail: Dict[str, Any]) -> Dict[str, Any]:
        # Redmine 6 uses `name`; older/test payloads may use `prop_key`.
        field = detail.get("name") or detail.get("prop_key", "")
        old_value = detail.get("old_value")
        new_value = detail.get("new_value")
        custom_definition = custom_field_definition(detail)
        if custom_definition:
            field = custom_definition["key"]
            if custom_definition["boolean"]:
                old_value = "はい" if redmine_bool(old_value) else "いいえ"
                new_value = "はい" if redmine_bool(new_value) else "いいえ"
        elif field in ("assigned_to", "assigned_to_id"):
            old_value = _user_name_for_audit(old_value, user_names)
            new_value = _user_name_for_audit(new_value, user_names)
        elif field in ("status", "status_id"):
            old_value = _status_name_for_audit(old_value, status_names)
            new_value = _status_name_for_audit(new_value, status_names)
        elif field in ("priority", "priority_id"):
            old_value = _priority_name_for_audit(old_value, priority_names)
            new_value = _priority_name_for_audit(new_value, priority_names)
        return {
            "field": field,
            "display_field": (
                custom_definition["label"]
                if custom_definition
                else _field_display_name(field)
            ),
            "old_value": old_value,
            "new_value": new_value,
        }

    for j in journals:
        body = j.get("notes", "")
        details = [
            detail
            for detail in j.get("details", [])
            if not (
                (definition := custom_field_definition(detail))
                and definition.get("hidden")
            )
        ]
        author_obj = j.get("user")
        author_name = ""
        if isinstance(author_obj, dict):
            author_name = author_obj.get("name", "")
        elif isinstance(author_obj, str):
            author_name = author_obj

        entry: Dict[str, Any] = {
            "author": author_name,
            "created_on": j.get("created_on", ""),
        }

        has_comment = bool(body)
        has_changes = len(details) > 0

        if has_comment and has_changes:
            entry["type"] = "both"
            entry["comment"] = body
            entry["changes"] = [change_dict(d) for d in details]
        elif has_comment:
            entry["type"] = "comment"
            entry["comment"] = body
            entry["changes"] = []
        elif has_changes:
            entry["type"] = "change"
            entry["changes"] = [change_dict(d) for d in details]
        else:
            # Journal with no notes and no details -- skip it.
            continue

        entries.append(entry)
    return entries


def _user_name_for_audit(
    value: Any,
    user_names: Dict[int, str],
) -> Any:
    """Replace a Redmine user ID with its display name when available."""
    if value in (None, ""):
        return value
    try:
        return user_names.get(int(value), value)
    except (TypeError, ValueError):
        return value


def _status_name_for_audit(
    value: Any,
    status_names: Dict[int, str],
) -> Any:
    """Replace a Redmine status ID with its display name when available."""
    if value in (None, ""):
        return value
    try:
        return status_names.get(int(value), value)
    except (TypeError, ValueError):
        return value


def _priority_name_for_audit(
    value: Any,
    priority_names: Dict[int, str],
) -> Any:
    """Replace a Redmine priority ID with its display name when available."""
    if value in (None, ""):
        return value
    try:
        return priority_names.get(int(value), value)
    except (TypeError, ValueError):
        return value
