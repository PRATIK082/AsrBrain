"""IDOR / cross-tenant integration tests."""
from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from src.ingestion import migrations as mig
from src.security import auth, workspaces
from src.config.settings import settings


def _ensure_user(email, password="password-123456"):
    conn = mig and __import__("sqlite3").connect(settings.canonical_db)
    mig.migrate(conn)
    row = conn.execute("SELECT user_id FROM users WHERE email=?", (email,)).fetchone()
    if row:
        uid = row[0]
    else:
        uid = auth.create_user(conn, email, password)
    # ensure a workspace membership
    ws_rows = conn.execute(
        "SELECT workspace_id FROM workspace_memberships WHERE user_id=?", (uid,)).fetchall()
    if not ws_rows:
        ws = workspaces.create_workspace(conn, email.split("@")[0], email.split("@")[0], uid)
        workspaces.add_member(conn, ws, uid, "owner", uid)
    conn.commit()
    conn.close()
    return uid


def _login(c, email, password="password-123456"):
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r


@pytest.fixture()
def two_users():
    _ensure_user("alice@example.com")
    _ensure_user("bob@example.com")
    return "alice@example.com", "bob@example.com"


def test_conversation_idor(two_users):
    alice, bob = two_users
    ca = TestClient(app)
    cb = TestClient(app)
    _login(ca, alice)
    _login(cb, bob)
    cid = ca.post("/api/conversations", json={"title": "secret"}).json()["id"]
    # Bob cannot read/export Alice's conversation
    assert cb.get(f"/api/conversations/{cid}").status_code in (403, 404)
    assert cb.get(f"/api/conversations/{cid}/export").status_code in (403, 404)
    # Alice can
    assert ca.get(f"/api/conversations/{cid}").status_code == 200
    assert ca.get(f"/api/conversations/{cid}/export").status_code == 200


def test_conversation_list_isolation(two_users):
    alice, bob = two_users
    ca = TestClient(app)
    cb = TestClient(app)
    _login(ca, alice)
    _login(cb, bob)
    title = "alice-only-conv"
    ca.post("/api/conversations", json={"title": title})
    bob_list = cb.get("/api/conversations").json()
    assert all(c.get("title") != title for c in bob_list)


def test_document_preview_idor(two_users):
    alice, bob = two_users
    # Create a document owned by Bob's workspace in DB
    conn = sqlite3.connect(settings.canonical_db)
    mig.migrate(conn)
    # find bob workspace
    cur = conn.execute(
        "SELECT w.workspace_id FROM workspaces w JOIN workspace_memberships m "
        "ON m.workspace_id=w.workspace_id JOIN users u ON u.user_id=m.user_id "
        "WHERE u.email=?", ("bob@example.com",))
    ws_b = cur.fetchone()[0]
    uid_b = conn.execute("SELECT user_id FROM users WHERE email=?", ("bob@example.com",)).fetchone()[0]
    conn.execute(
        "INSERT OR REPLACE INTO documents(document_id, source_pdf, workspace_id, owner_user_id) "
        "VALUES (?,?,?,?)", ("doc-bob", "bob.pdf", ws_b, uid_b))
    conn.commit()
    conn.close()

    ca = TestClient(app)
    cb = TestClient(app)
    _login(ca, alice)
    _login(cb, bob)
    # Bob can access (source missing -> 404 not 403)
    assert cb.get("/api/documents/doc-bob/preview").status_code in (200, 404)
    # Alice denied
    assert ca.get("/api/documents/doc-bob/preview").status_code == 403