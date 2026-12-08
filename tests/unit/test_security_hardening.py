"""Security hardening unit tests: RBAC, tenant isolation, local-only providers."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.ingestion import migrations as mig
from src.security import auth, workspaces, permissions
from src.security.context import SecurityContext, check_access
from src.security.workspaces import authorized_document_ids
from src.generation import providers


def _db(tmp_path: Path):
    conn = sqlite3.connect(str(tmp_path / "t.db"))
    mig.migrate(conn)
    return conn


def test_cross_tenant_check_access():
    ctx = SecurityContext(user_id="u", tenant_id="a", audit_request_id="1")
    ok, _ = check_access(ctx, {"tenant_id": "b"})
    assert not ok
    ok2, _ = check_access(ctx, {"tenant_id": "a"})
    assert ok2


def test_rbac_permission_denial():
    assert permissions.has_permission("viewer", "workspace.manage") is False
    assert permissions.has_permission("owner", "workspace.manage") is True
    with pytest.raises(PermissionError):
        permissions.require_role("viewer", "workspace.manage")


def test_authorized_document_ids_isolation(tmp_path):
    conn = _db(tmp_path)
    uid_a = auth.create_user(conn, "a@example.com", "password-123456")
    uid_b = auth.create_user(conn, "b@example.com", "password-123456")
    ws_a = workspaces.create_workspace(conn, "wsa", "wsa", uid_a)
    ws_b = workspaces.create_workspace(conn, "wsb", "wsb", uid_b)
    workspaces.add_member(conn, ws_a, uid_a, "owner", uid_a)
    workspaces.add_member(conn, ws_b, uid_b, "owner", uid_b)
    # document owned by workspace B
    conn.execute(
        "INSERT INTO documents(document_id, source_pdf, workspace_id, owner_user_id) VALUES (?,?,?,?)",
        ("doc-b", "b.pdf", ws_b, uid_b),
    )
    conn.commit()
    allowed_a = authorized_document_ids(conn, uid_a, ws_a, "owner")
    allowed_b = authorized_document_ids(conn, uid_b, ws_b, "owner")
    assert "doc-b" not in allowed_a
    assert "doc-b" in allowed_b
    conn.close()


def test_local_provider_enforcement_blocks_cloud(monkeypatch):
    monkeypatch.setenv("ASRBRAIN_STRICT_LOCAL_ONLY", "true")
    from src.config.settings import settings
    settings.strict_local_only = True
    spec = providers.ProviderSpec(kind="openai_compat", model="gpt", base_url="https://api.openai.com/v1")
    with pytest.raises(PermissionError):
        providers.enforce_local_provider(spec)
    draft, note = providers.complete("hi", spec)
    assert draft == "" and note


def test_local_provider_allows_ollama():
    spec = providers.ProviderSpec(kind="ollama", model="x", base_url="http://127.0.0.1:11434")
    providers.enforce_local_provider(spec)
    assert providers.is_local_provider(spec) is True


def test_security_context_allowed_providers():
    ctx = SecurityContext(user_id="u", tenant_id="t", allowed_model_providers=["ollama"],
                          audit_request_id="1")
    spec = providers.ProviderSpec(kind="openai_compat", model="x", base_url="http://127.0.0.1:8000")
    with pytest.raises(PermissionError):
        providers.enforce_local_provider(spec, ctx=ctx)