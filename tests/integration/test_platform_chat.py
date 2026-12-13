"""Integration test for quickstart scenario A - mixed corpus cited answer (spec 001, T023).

End-to-end through the HTTP API: a workspace ingests a small mixed fixture corpus
(Markdown + text), asks a question whose answer lives in exactly one file and must
receive a cited ANSWERED answer, then asks an unanswerable question and must
receive ABSTAIN with the missing source named (constitution Principle I).

The canonical store is isolated in a temp directory; the corpus is written at test
time so the test carries its own data.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.api import main as api_main
from apps.api.main import app
from src.config.settings import settings
from src.ingestion import migrations as mig
from src.security import auth, workspaces
import src.workflows.stages as stages

pytestmark = pytest.mark.integration

CHAT_PATH = "/api/v1/workspaces/{workspace_id}/chat"
CITATION_RE = re.compile(r"\[[^\[\],]+,\s*[^\[\],]+,\s*[^\[\],]+,\s*[^\[\]]+\]")
PASSWORD = "password-123456"

MOTOR_CONTROL = """# Motor Control Requirements

## Overcurrent Protection
MTR-001 The motor controller shall limit the phase current to 12.5 A in overcurrent mode.

## Thermal Protection
MTR-002 The motor controller shall derate above 80 C.
"""

DIAGNOSTICS = """# Diagnostics

## Fault Codes
DTC-U0100 Undervoltage is reported when the supply falls below 9.0 V.

## Recovery
DTC-U0100 clears after the supply exceeds 10.5 V for 2 s.
"""

BUS_CONFIG = """## CAN Configuration
CAN-A The chassis bus runs at 500 kbit/s with a sample point of 80%.
"""


@pytest.fixture()
def platform(tmp_path, monkeypatch) -> SimpleNamespace:
    """Isolated store + API client + a mixed fixture corpus on disk."""
    db = tmp_path / "canonical.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "canonical_db", str(db))
    monkeypatch.setattr(api_main, "_pipe", None)

    conn = sqlite3.connect(str(db))
    mig.migrate(conn)
    user_id = auth.create_user(conn, "engineer@example.com", PASSWORD)
    workspace_id = workspaces.create_workspace(conn, "us1-platform", None, user_id)
    workspaces.add_member(conn, workspace_id, user_id, "editor", user_id)
    token = auth.create_session(conn, user_id)

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "motor_control.md").write_text(MOTOR_CONTROL, encoding="utf-8")
    (corpus / "diagnostics.md").write_text(DIAGNOSTICS, encoding="utf-8")
    (corpus / "bus_config.txt").write_text(BUS_CONFIG, encoding="utf-8")

    client = TestClient(app)
    yield SimpleNamespace(client=client, conn=conn, ws=workspace_id, token=token,
                          corpus=corpus)
    conn.close()


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# Deterministic model text at the seam the existing suite stubs
# (src/workflows/stages.py imports `generate as _generate`). Ingestion,
# retrieval, the endpoint and the answer contract stay real.
def _grounded_generate(query, evidence, comparison=False, spec=None, intent=""):
    parts = [f"{(c.get('normalized_text') or c.get('text') or '').strip()} [E{i}]."
             for i, c in enumerate(evidence, 1)]
    return {"draft": " ".join(parts), "llm": "mock"}


def _ungrounded_generate(query, evidence, comparison=False, spec=None, intent=""):
    return {"draft": "The workspace evidence does not cover this question.", "llm": "mock"}


def _chat(platform: SimpleNamespace, query: str):
    return platform.client.post(
        CHAT_PATH.format(workspace_id=platform.ws),
        json={"query": query},
        headers=_headers(platform.token),
    )


def _ingest(platform: SimpleNamespace) -> dict:
    r = platform.client.post(
        "/api/sources/register",
        json={
            "name": "us1-fixture",
            "location": str(platform.corpus),
            "kind": "mixed",
            "workspace_id": platform.ws,
        },
        headers=_headers(platform.token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "indexed"
    assert body["chunks"] > 0
    # Rebuild the retrieval pipeline from the freshly ingested corpus.
    api_main._pipe = None
    return body


def test_scenario_a_mixed_corpus_cited_answer(platform, monkeypatch):
    monkeypatch.setattr(stages, "_generate", _grounded_generate)
    _ingest(platform)

    r = _chat(platform, "What current limit does MTR-001 require?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "ANSWERED", body
    # Exact requirement token and the number+unit appear verbatim in the answer.
    assert "MTR-001" in body["answer"]
    assert "12.5 A" in body["answer"]
    # Every claim is cited as [doc, version, section, page].
    assert CITATION_RE.search(body["answer"]), body["answer"]
    assert body["evidence"], "ANSWERED answer must carry evidence"
    documents = {item["document_id"] for item in body["evidence"]}
    assert documents, "evidence must reference at least one document"
    assert isinstance(body["confidence"], (int, float))
    assert 0.0 <= body["confidence"] <= 1.0
    assert isinstance(body["trace_id"], str) and body["trace_id"]


def test_scenario_a_unknown_topic_abstains(platform, monkeypatch):
    monkeypatch.setattr(stages, "_generate", _ungrounded_generate)
    _ingest(platform)

    r = _chat(platform, "What is the maximum torque of the motor controller?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "ABSTAIN", body
    # ABSTAIN names the missing source instead of inventing an answer.
    assert isinstance(body["missing"], list) and body["missing"]
    assert all(isinstance(m, str) and m for m in body["missing"])
    assert "Nm" not in body["answer"]


def test_golden_platform_fixture_is_valid():
    """T032: the US1 golden cases follow the existing golden-set schema."""
    from src.evaluation.golden import CATEGORIES, validate

    path = Path(__file__).resolve().parents[1] / "fixtures" / "golden_platform.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(items, list) and items
    assert validate(items) == []
    assert any(item["answerable"] for item in items)
    assert any(not item["answerable"] for item in items)
    assert all(item["category"] in CATEGORIES for item in items)
    # Platform EvaluationCase fields required by data-model.md / T078.
    for item in items:
        assert item["capability"] == "rag"
        assert isinstance(item["checks"], dict) and item["checks"]
