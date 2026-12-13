"""Unit tests for the append-only audit-event writer (src/security/audit.py).

The writer must map its arguments onto the ``AuditEvent`` columns
(workspace_id, actor, action, object_ref, ts) of the ``audit_events`` table and
must never expose an update or delete path.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from src.ingestion import migrations as mig
from src.schema.platform import AuditEvent
from src.security import audit

NOW = datetime(2026, 2, 3, 4, 5, 6, tzinfo=timezone.utc)


@pytest.fixture()
def conn(tmp_path):
    connection = sqlite3.connect(str(tmp_path / "canonical.db"))
    mig.migrate(connection)
    yield connection
    connection.close()


def _row(conn: sqlite3.Connection, event_id: str):
    return conn.execute(
        "SELECT event_id, workspace_id, actor_user_id, action, target_type, "
        "target_id, metadata_json, created_at, actor, object_ref, ts "
        "FROM audit_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()


def test_record_audit_event_maps_to_audit_event_columns(conn) -> None:
    event_id = audit.record_audit_event(
        conn,
        workspace_id="ws-1",
        actor="user-1",
        action="query",
        object_ref="conv-1",
        ts=NOW,
        metadata={"query": "MTR-001"},
        event_id="evt-fixed",
    )

    assert event_id == "evt-fixed"
    row = _row(conn, "evt-fixed")
    assert row is not None
    # AuditEvent fields: workspace_id, actor, action, object_ref, ts.
    assert row[1] == "ws-1"
    assert row[8] == "user-1"
    assert row[3] == "query"
    assert row[9] == "conv-1"
    assert row[10] == NOW.isoformat()
    # The legacy auth-slice columns carry the same values.
    assert row[2] == "user-1"
    assert row[4] == "object"
    assert row[5] == "conv-1"
    assert row[7] == NOW.isoformat()
    assert json.loads(row[6]) == {"query": "MTR-001"}


def test_record_audit_event_generates_id_and_timestamp(conn) -> None:
    event_id = audit.record_audit_event(
        conn,
        workspace_id=None,
        actor="system",
        action="ingest",
        object_ref="src-1",
    )

    assert event_id.startswith("evt-")
    row = _row(conn, event_id)
    assert row[1] is None  # deployment-wide events have no workspace
    parsed_ts = datetime.fromisoformat(row[10])
    assert parsed_ts.tzinfo is not None


def test_record_event_accepts_audit_event_model(conn) -> None:
    event = AuditEvent(
        id="evt-model",
        workspace_id="ws-2",
        actor="user-2",
        action="approve",
        object_ref="prop-1",
        ts=NOW,
    )

    assert audit.record_event(conn, event) == "evt-model"
    row = _row(conn, "evt-model")
    assert row[1] == "ws-2"
    assert row[3] == "approve"
    assert row[8] == "user-2"
    assert row[9] == "prop-1"
    assert row[10] == NOW.isoformat()


def test_record_event_accepts_mapping(conn) -> None:
    event = {
        "id": "evt-map",
        "workspace_id": "ws-3",
        "actor": "user-3",
        "action": "read",
        "object_ref": "doc-1",
        "ts": NOW.isoformat(),
    }

    assert audit.record_event(conn, event) == "evt-map"
    row = _row(conn, "evt-map")
    assert row[1] == "ws-3"
    assert row[3] == "read"
    assert row[8] == "user-3"
    assert row[9] == "doc-1"
    assert row[10] == NOW.isoformat()


def test_record_query_event_sets_query_action(conn) -> None:
    event_id = audit.record_query_event(
        conn, workspace_id="ws-1", actor="user-1", object_ref="conv-9"
    )

    assert audit.QUERY_ACTION == "query"
    row = _row(conn, event_id)
    assert row[3] == "query"


def test_writer_only_issues_insert_statements(conn) -> None:
    class _RecordingConnection:
        def __init__(self, connection: sqlite3.Connection) -> None:
            self._connection = connection
            self.statements: list[str] = []

        def execute(self, sql: str, params=()):
            self.statements.append(sql)
            return self._connection.execute(sql, params)

        def commit(self) -> None:
            self._connection.commit()

    recorder = _RecordingConnection(conn)
    audit.record_audit_event(
        recorder, workspace_id="ws-1", actor="u", action="query", object_ref="o"
    )

    assert recorder.statements
    assert all(stmt.lstrip().upper().startswith("INSERT") for stmt in recorder.statements)
    assert not any(
        verb in stmt.upper()
        for stmt in recorder.statements
        for verb in ("UPDATE", "DELETE", "REPLACE")
    )
    # No mutation API is exposed by the module.
    assert not hasattr(audit, "update_audit_event")
    assert not hasattr(audit, "delete_audit_event")


def test_duplicate_event_id_is_rejected_not_updated(conn) -> None:
    audit.record_audit_event(
        conn,
        workspace_id="ws-1",
        actor="first",
        action="query",
        object_ref="conv-1",
        event_id="evt-dup",
    )

    with pytest.raises(sqlite3.IntegrityError):
        audit.record_audit_event(
            conn,
            workspace_id="ws-1",
            actor="second",
            action="delete",
            object_ref="conv-1",
            event_id="evt-dup",
        )

    rows = conn.execute(
        "SELECT actor, action FROM audit_events WHERE event_id = 'evt-dup'"
    ).fetchall()
    assert rows == [("first", "query")]
