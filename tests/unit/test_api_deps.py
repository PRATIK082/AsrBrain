"""Unit tests for workspace-scoped, role-checked API dependencies (apps/api/deps.py).

Uses a seeded temp SQLite canonical store and calls the dependencies directly
(the same functions FastAPI injects), so the role matrix and the 401/403/404
paths are exercised without booting the retrieval pipeline.
"""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from apps.api import deps
from src.ingestion import migrations as mig
from src.security import auth, workspaces

PASSWORD = "password-123456"


@pytest.fixture()
def store(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "canonical.db"))
    conn.execute("PRAGMA foreign_keys = ON")
    mig.migrate(conn)
    yield conn
    conn.close()


@pytest.fixture()
def seeded(store):
    owner = auth.create_user(store, "owner@example.com", PASSWORD)
    workspace_id = workspaces.create_workspace(store, "Test workspace", None, owner)
    users = {"owner": owner}
    for role in ("viewer", "editor", "approver", "admin"):
        user_id = auth.create_user(store, f"{role}@example.com", PASSWORD)
        workspaces.add_member(store, workspace_id, user_id, role, owner)
        users[role] = user_id
    stranger = auth.create_user(store, "stranger@example.com", PASSWORD)
    return SimpleNamespace(
        conn=store, workspace_id=workspace_id, users=users, stranger=stranger
    )


def _access(seeded: SimpleNamespace, role: str) -> deps.WorkspaceAccess:
    return deps.get_workspace_access(
        workspace_id=seeded.workspace_id,
        user_id=seeded.users[role],
        conn=seeded.conn,
    )


def _request(*, headers: dict[str, str] | None = None, query: str = "",
             path_params: dict[str, str] | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [
            (name.lower().encode(), value.encode())
            for name, value in (headers or {}).items()
        ],
        "query_string": query.encode(),
        "path_params": path_params or {},
        "server": ("testserver", 80),
        "scheme": "http",
    }
    return Request(scope)


@pytest.mark.parametrize("role", ["viewer", "editor", "approver", "admin"])
def test_get_workspace_access_returns_membership_role(seeded, role: str) -> None:
    access = _access(seeded, role)

    assert access == deps.WorkspaceAccess(
        workspace_id=seeded.workspace_id,
        user_id=seeded.users[role],
        role=role,
    )


def test_non_member_gets_404(seeded) -> None:
    with pytest.raises(HTTPException) as exc:
        deps.get_workspace_access(
            workspace_id=seeded.workspace_id,
            user_id=seeded.stranger,
            conn=seeded.conn,
        )

    assert exc.value.status_code == 404


def test_viewer_can_read_but_cannot_upload(seeded) -> None:
    access = _access(seeded, "viewer")

    assert deps.require_permission("document.read")(access=access) is access
    with pytest.raises(HTTPException) as exc:
        deps.require_permission("document.upload")(access=access)
    assert exc.value.status_code == 403


def test_editor_can_upload(seeded) -> None:
    access = _access(seeded, "editor")

    assert deps.require_permission("document.upload")(access=access) is access


def test_only_approver_and_admin_can_approve_proposals(seeded) -> None:
    for role in ("approver", "admin"):
        access = _access(seeded, role)
        assert deps.require_permission("proposal.approve")(access=access) is access
    for role in ("viewer", "editor"):
        with pytest.raises(HTTPException) as exc:
            deps.require_permission("proposal.approve")(access=_access(seeded, role))
        assert exc.value.status_code == 403


def test_admin_can_manage_members_editor_cannot(seeded) -> None:
    assert deps.require_permission("members.manage")(access=_access(seeded, "admin"))
    with pytest.raises(HTTPException) as exc:
        deps.require_permission("members.manage")(access=_access(seeded, "editor"))
    assert exc.value.status_code == 403


def test_require_permission_dependency_name() -> None:
    assert deps.require_permission("document.upload").__name__ == "require_document_upload"


def test_get_current_user_resolves_bearer_token(seeded) -> None:
    token = auth.create_session(seeded.conn, seeded.users["viewer"])
    request = _request(headers={"Authorization": f"Bearer {token}"})

    assert deps.get_current_user(request, conn=seeded.conn) == seeded.users["viewer"]


def test_get_current_user_resolves_session_cookie(seeded) -> None:
    token = auth.create_session(seeded.conn, seeded.users["editor"])
    request = _request(headers={"Cookie": f"asrbrain_session={token}"})

    assert deps.get_current_user(request, conn=seeded.conn) == seeded.users["editor"]


@pytest.mark.parametrize(
    "http_request",
    [
        _request(),
        _request(headers={"Authorization": "Bearer not-a-session"}),
    ],
)
def test_get_current_user_rejects_missing_or_invalid_token(
    seeded, http_request
) -> None:
    with pytest.raises(HTTPException) as exc:
        deps.get_current_user(http_request, conn=seeded.conn)

    assert exc.value.status_code == 401


def test_get_workspace_id_prefers_explicit_scope(seeded) -> None:
    request = _request(
        headers={"X-Workspace-ID": "ws-header"},
        query="workspace_id=ws-query",
        path_params={"workspace_id": "ws-path"},
    )

    assert (
        deps.get_workspace_id(
            request, conn=seeded.conn, user_id=seeded.users["viewer"]
        )
        == "ws-path"
    )


def test_get_workspace_id_falls_back_to_first_membership(seeded) -> None:
    request = _request()

    assert (
        deps.get_workspace_id(
            request, conn=seeded.conn, user_id=seeded.users["viewer"]
        )
        == seeded.workspace_id
    )


def test_get_workspace_id_without_membership_returns_context_default(seeded) -> None:
    request = _request()

    assert (
        deps.get_workspace_id(
            request, conn=seeded.conn, user_id=seeded.stranger
        )
        == deps.context_workspace_id()
    )
