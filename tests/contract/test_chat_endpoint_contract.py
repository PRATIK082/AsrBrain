"""Contract tests for ``POST /api/v1/workspaces/{workspace_id}/chat`` (spec 001, T022).

These tests pin the REST contract in
``specs/001-ai-brain-platform/contracts/api.md`` (chat endpoint) together with the
answer contract from the constitution (Principle I): the request/response schema,
workspace scoping, permission behavior and the ANSWERED / PARTIAL / ABSTAIN shapes
with their evidence citation fields.

The canonical store is seeded directly so the contract of the chat endpoint is
tested independently of the ingestion pipeline.  Tables and columns follow
``specs/001-ai-brain-platform/data-model.md`` (Document, Chunk, Evidence).
"""
from __future__ import annotations

import json
import re
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.api import main as api_main
from apps.api.main import app
from src.config.settings import settings
from src.ingestion import migrations as mig
from src.security import auth, workspaces
import src.workflows.stages as stages

pytestmark = pytest.mark.contract

CHAT_PATH = "/api/v1/workspaces/{workspace_id}/chat"
OUTCOMES = {"ANSWERED", "PARTIAL", "ABSTAIN"}
EVIDENCE_KINDS = {"document", "code", "database_row", "research_cell"}
# [doc, version, section, page] - every field non-empty, page may be rendered
# as a number or a placeholder for non-paged sources.
CITATION_RE = re.compile(r"\[[^\[\],]+,\s*[^\[\],]+,\s*[^\[\],]+,\s*[^\[\]]+\]")
PASSWORD = "password-123456"


def _seed_user_and_workspace(conn: sqlite3.Connection, email: str,
                             role: str = "editor") -> tuple[str, str, str]:
    """Create a user, a workspace with membership, and a session token."""
    user_id = auth.create_user(conn, email, PASSWORD)
    workspace_id = workspaces.create_workspace(conn, email.split("@")[0], None, user_id)
    workspaces.add_member(conn, workspace_id, user_id, role, user_id)
    token = auth.create_session(conn, user_id)
    return user_id, workspace_id, token


def _seed_document(conn: sqlite3.Connection, workspace_id: str, document_id: str,
                   title: str, version: str, text: str, section: str, page: int,
                   requirement_ids: tuple[str, ...] = ()) -> str:
    """Persist one Document + one Chunk shaped like data-model.md, return chunk id."""
    chunk_id = f"chunk-{document_id}"
    conn.execute(
        "INSERT INTO documents(document_id, source_pdf, sha256, title, workspace_id, "
        "version, mime, content_hash, document_type) VALUES (?,?,?,?,?,?,?,?,?)",
        (document_id, f"{title}.md", document_id, title, workspace_id, version,
         "text/markdown", f"doc-hash-{document_id}", "spec"),
    )
    conn.execute(
        "INSERT INTO chunks(chunk_id, document_id, source_pdf, workspace_id, ordinal, "
        "section_title, section_path, page, page_start, page_end, autosar_release, "
        "requirement_ids, api_names, ecu_parameters, chunk_kind, document_type, text, "
        "normalized_text, content_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (chunk_id, document_id, f"{title}.md", workspace_id, 1,
         section, json.dumps([section]), page, page, page, version,
         json.dumps(list(requirement_ids)), "[]", "[]", "text", "spec", text, text,
         f"chunk-hash-{document_id}"),
    )
    return chunk_id


@pytest.fixture()
def platform(tmp_path, monkeypatch) -> SimpleNamespace:
    """Isolated canonical store: workspace A has a corpus, workspace B has another."""
    db = tmp_path / "canonical.db"
    # All relative stores (hybrid index, chat store, source registry) follow the cwd,
    # so a temp cwd keeps the developer checkout untouched.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "canonical_db", str(db))
    monkeypatch.setattr(api_main, "_pipe", None)
    conn = sqlite3.connect(str(db))
    mig.migrate(conn)

    alice_id, ws_a, alice_token = _seed_user_and_workspace(conn, "alice@example.com")
    _seed_document(
        conn, ws_a, "doc-a", "motor_control", "R1.0",
        "MTR-001 The motor controller shall limit the phase current to 12.5 A "
        "in overcurrent mode.",
        "Overcurrent Protection", 7, ("MTR-001",),
    )
    _, ws_b, _ = _seed_user_and_workspace(conn, "bob@example.com")
    _seed_document(
        conn, ws_b, "doc-b", "zebra_spec", "R2.0",
        "ZEBRA-9931 The zebra subsystem shall operate at 48 V.",
        "Zebra Requirements", 3, ("ZEBRA-9931",),
    )
    conn.commit()

    client = TestClient(app)
    yield SimpleNamespace(client=client, conn=conn, ws_a=ws_a, ws_b=ws_b,
                          user_id=alice_id, token=alice_token)
    conn.close()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# Deterministic drafts for the LLM seam the existing suite already stubs
# (src/workflows/stages.py imports `generate as _generate`). Retrieval, the
# endpoint and the answer contract stay real; only the model text is fixed.
def _grounded_generate(query, evidence, comparison=False, spec=None, intent=""):
    parts = [f"{(c.get('normalized_text') or c.get('text') or '').strip()} [E{i}]."
             for i, c in enumerate(evidence, 1)]
    return {"draft": " ".join(parts), "llm": "mock"}


def _partially_cited_generate(query, evidence, comparison=False, spec=None, intent=""):
    first = (evidence[0].get("normalized_text") or evidence[0].get("text") or "") if evidence else ""
    return {"draft": f"{first} [E1]. An additional sentence without any citation.",
            "llm": "mock"}


def _ungrounded_generate(query, evidence, comparison=False, spec=None, intent=""):
    return {"draft": "The workspace evidence does not cover this question.", "llm": "mock"}


def _chat(platform: SimpleNamespace, workspace_id: str, query: str,
          headers: dict[str, str] | None = None, body: dict | None = None):
    return platform.client.post(
        CHAT_PATH.format(workspace_id=workspace_id),
        json=body if body is not None else {"query": query},
        headers=_auth(platform.token) if headers is None else headers,
    )


def _assert_evidence_shape(evidence: list[dict]) -> None:
    assert evidence, "a non-abstaining answer must carry evidence"
    for item in evidence:
        assert isinstance(item, dict)
        for field in ("kind", "document_id", "version", "section", "page", "score"):
            assert field in item, f"evidence item missing contract field '{field}': {item}"
        assert item["kind"] in EVIDENCE_KINDS
        assert isinstance(item["document_id"], str) and item["document_id"]
        assert isinstance(item["version"], str)
        assert isinstance(item["section"], str)
        assert item["page"] is None or isinstance(item["page"], int)
        assert isinstance(item["score"], (int, float))


def test_chat_requires_authentication(platform):
    r = platform.client.post(CHAT_PATH.format(workspace_id=platform.ws_a),
                             json={"query": "anything"})
    assert r.status_code == 401


def test_chat_rejects_non_member(platform):
    # Bob is authenticated but is not a member of workspace A.
    bob_id = platform.conn.execute(
        "SELECT user_id FROM users WHERE email=?", ("bob@example.com",)).fetchone()[0]
    bob_token = auth.create_session(platform.conn, bob_id)
    r = _chat(platform, platform.ws_a, "What current limit does MTR-001 require?",
              headers=_auth(bob_token))
    assert r.status_code == 404


def test_chat_allows_viewer_member(platform):
    viewer_id = auth.create_user(platform.conn, "viewer@example.com", PASSWORD)
    workspaces.add_member(platform.conn, platform.ws_a, viewer_id, "viewer", viewer_id)
    viewer_token = auth.create_session(platform.conn, viewer_id)
    r = _chat(platform, platform.ws_a, "What is the purpose of the motor controller?",
              headers=_auth(viewer_token))
    assert r.status_code == 200, r.text


def test_chat_request_requires_query(platform):
    r = _chat(platform, platform.ws_a, query="", body={})
    assert r.status_code == 422


def test_chat_answered_shape_with_citations(platform, monkeypatch):
    monkeypatch.setattr(stages, "_generate", _grounded_generate)
    r = _chat(platform, platform.ws_a, "What current limit does MTR-001 require?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] in OUTCOMES
    assert body["outcome"] == "ANSWERED"
    assert isinstance(body["answer"], str) and body["answer"].strip()
    # Every claim is cited as [doc, version, section, page].
    assert CITATION_RE.search(body["answer"]), body["answer"]
    # The exact token from the cited evidence appears verbatim.
    assert "MTR-001" in body["answer"]
    assert "12.5 A" in body["answer"]
    assert isinstance(body["confidence"], (int, float))
    assert 0.0 <= body["confidence"] <= 1.0
    _assert_evidence_shape(body["evidence"])
    assert isinstance(body["missing"], list)
    assert isinstance(body["trace_id"], str) and body["trace_id"]


def test_chat_abstain_shape(platform, monkeypatch):
    # An ungrounded draft must never be returned as an answer.
    monkeypatch.setattr(stages, "_generate", _ungrounded_generate)
    r = _chat(platform, platform.ws_a, "What is the maximum torque of the motor controller?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "ABSTAIN"
    # ABSTAIN states which source is needed - never a fabricated answer.
    assert isinstance(body["missing"], list) and body["missing"]
    assert all(isinstance(m, str) and m for m in body["missing"])
    assert isinstance(body["answer"], str)
    assert isinstance(body["trace_id"], str) and body["trace_id"]


def test_chat_partial_shape(platform, monkeypatch):
    # First half is in the corpus, second half is not: the contract outcome is PARTIAL
    # with the missing information stated (constitution Principle I).
    monkeypatch.setattr(stages, "_generate", _partially_cited_generate)
    r = _chat(platform, platform.ws_a,
              "What current limit does MTR-001 require, and what is the CAN bus baud rate?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "PARTIAL"
    assert isinstance(body["missing"], list) and body["missing"]
    assert "12.5 A" in body["answer"]


def test_chat_is_scoped_to_the_requested_workspace(platform, monkeypatch):
    # ZEBRA-9931 exists only in workspace B; asking in workspace A must not leak it.
    monkeypatch.setattr(stages, "_generate", _grounded_generate)
    r = _chat(platform, platform.ws_a, "What voltage does ZEBRA-9931 require?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert all(item["document_id"] != "doc-b" for item in body["evidence"])
    # The zebra fact must not leak into the answer (the query itself may echo back).
    assert "48 V" not in body["answer"]
    assert "zebra subsystem" not in body["answer"].lower()
