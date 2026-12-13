"""FastAPI dependencies for workspace-scoped, role-checked platform endpoints.

Workspace resolution prefers an explicit request scope (path, query or
``X-Workspace-ID`` header), then the workspace contextvar from
``src/system/context.py`` (falling back to the deployment default), then the
caller's first workspace.

The role always comes from the canonical membership table for the authenticated
user - never from client input.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from src.config.settings import settings
from src.ingestion.migrations import migrate as migrate_canonical
from src.security.auth import resolve_session
from src.security.permissions import has_permission
from src.security.workspaces import get_membership, list_workspaces_for_user
from src.system.context import get_workspace_id as context_workspace_id


def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a canonical-store connection; FastAPI closes it after the request."""
    # check_same_thread=False: a sync generator dependency may enter and exit on
    # different threadpool threads.
    conn = sqlite3.connect(settings.canonical_db, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    migrate_canonical(conn)
    try:
        yield conn
    finally:
        conn.close()


def _session_token(request: Request) -> str | None:
    token = request.cookies.get("asrbrain_session")
    if token:
        return token
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    return None


def get_current_user(
    request: Request,
    conn: sqlite3.Connection = Depends(get_connection),
) -> str:
    """Resolve the authenticated user id from the session cookie or bearer token."""
    token = _session_token(request)
    if not token:
        raise HTTPException(401, "authentication required")
    user_id = resolve_session(conn, token)
    if not user_id:
        raise HTTPException(401, "authentication required")
    return user_id


def _explicit_workspace_id(request: Request) -> str | None:
    return (
        request.path_params.get("workspace_id")
        or request.query_params.get("workspace_id")
        or request.headers.get("x-workspace-id")
        or getattr(request.state, "workspace_id", None)
    )


def get_workspace_id(
    request: Request,
    conn: sqlite3.Connection = Depends(get_connection),
    user_id: str = Depends(get_current_user),
) -> str:
    """Resolve the workspace scope for this request."""
    explicit = _explicit_workspace_id(request)
    if explicit:
        return explicit
    context_ws = context_workspace_id()
    workspaces = list_workspaces_for_user(conn, user_id)
    if context_ws and any(w["workspace_id"] == context_ws for w in workspaces):
        return context_ws
    if workspaces:
        return workspaces[0]["workspace_id"]
    return context_ws


@dataclass(frozen=True)
class WorkspaceAccess:
    """Authenticated user's role inside one workspace."""

    workspace_id: str
    user_id: str
    role: str


def get_workspace_access(
    workspace_id: str = Depends(get_workspace_id),
    user_id: str = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_connection),
) -> WorkspaceAccess:
    """Require membership in the workspace and return the caller's role."""
    role = get_membership(conn, user_id, workspace_id)
    if not role:
        raise HTTPException(404, "workspace not found")
    return WorkspaceAccess(workspace_id=workspace_id, user_id=user_id, role=role)


def get_workspace_role(
    access: WorkspaceAccess = Depends(get_workspace_access),
) -> str:
    return access.role


def require_permission(permission: str) -> Callable[..., WorkspaceAccess]:
    """Dependency factory: 403 unless the caller's workspace role has ``permission``."""

    def dependency(
        access: WorkspaceAccess = Depends(get_workspace_access),
    ) -> WorkspaceAccess:
        if not has_permission(access.role, permission):
            raise HTTPException(403, "permission denied")
        return access

    dependency.__name__ = "require_" + permission.replace(".", "_")
    return dependency
