"""Append-only audit-event writer for platform actions.

The canonical record shape is ``AuditEvent`` from ``src/schema/platform.py``
(see specs/001-ai-brain-platform/data-model.md): ``id``, ``workspace_id``,
``actor``, ``action``, ``object_ref`` and ``ts``. That model is imported lazily
so this module also works while the platform schema is still being built; the
writer then uses the same field names directly.

Rows are only ever inserted into the existing ``audit_events`` table - this
module intentionally exposes no update or delete path.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any


def new_event_id() -> str:
    return "evt-" + uuid.uuid4().hex[:12]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(ts: datetime | str | None) -> str:
    if ts is None:
        return _utc_now().isoformat()
    if isinstance(ts, str):
        return ts
    return ts.isoformat()


def _audit_event_model() -> Any:
    """Return ``src.schema.platform.AuditEvent`` when the platform schema exists."""
    try:
        from src.schema.platform import AuditEvent
    except Exception:
        return None
    return AuditEvent


def _field(event: Any, name: str, default: Any = None) -> Any:
    if isinstance(event, dict):
        return event.get(name, default)
    return getattr(event, name, default)


def record_audit_event(
    conn: sqlite3.Connection,
    *,
    workspace_id: str | None,
    actor: str,
    action: str,
    object_ref: str,
    ts: datetime | str | None = None,
    metadata: dict[str, Any] | None = None,
    event_id: str | None = None,
) -> str:
    """Append one audit event and return its id. Never updates existing rows."""
    fields = {
        "id": event_id or new_event_id(),
        "workspace_id": workspace_id,
        "actor": actor,
        "action": action,
        "object_ref": object_ref,
        "ts": ts or _utc_now(),
    }
    model = _audit_event_model()
    if model is not None:
        try:
            event = model(**fields)
        except Exception:
            event = fields
        fields = {
            "id": _field(event, "id", fields["id"]),
            "workspace_id": _field(event, "workspace_id", fields["workspace_id"]),
            "actor": _field(event, "actor", fields["actor"]),
            "action": _field(event, "action", fields["action"]),
            "object_ref": _field(event, "object_ref", fields["object_ref"]),
            "ts": _field(event, "ts", fields["ts"]),
        }
    conn.execute(
        "INSERT INTO audit_events(event_id,workspace_id,actor_user_id,action,target_type,"
        "target_id,metadata_json,created_at,actor,object_ref,ts) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (fields["id"], fields["workspace_id"], fields["actor"], fields["action"], "object",
         fields["object_ref"], json.dumps(metadata or {}), _iso(fields["ts"]),
         # Platform AuditEvent columns (data-model.md): the same values as the
         # legacy auth-slice columns, so both readers see one event.
         fields["actor"], fields["object_ref"], _iso(fields["ts"])))
    conn.commit()
    return str(fields["id"])


def record_event(conn: sqlite3.Connection, event: Any,
                 metadata: dict[str, Any] | None = None) -> str:
    """Append an already-built AuditEvent (model instance or mapping)."""
    return record_audit_event(
        conn,
        workspace_id=_field(event, "workspace_id"),
        actor=_field(event, "actor", ""),
        action=_field(event, "action", ""),
        object_ref=_field(event, "object_ref", ""),
        ts=_field(event, "ts"),
        metadata=metadata,
        event_id=_field(event, "id"),
    )


QUERY_ACTION = "query"


def record_query_event(conn: sqlite3.Connection, *, workspace_id: str | None, actor: str,
                       object_ref: str, metadata: dict[str, Any] | None = None) -> str:
    """Append one ``query`` audit event for a chat/search request.

    ``AuditEvent.action`` is an open-ended string in data-model.md
    (``query``, ``ingest``, ``approve``, ...); the chat path records exactly one
    ``query`` event per request with the workspace, the acting user and the
    affected entity (the conversation), matching the append-only audit trail.
    """
    return record_audit_event(conn, workspace_id=workspace_id, actor=actor,
                              action=QUERY_ACTION, object_ref=object_ref,
                              metadata=metadata)
