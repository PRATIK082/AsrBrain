"""Workspace-scoped chat endpoint (spec 001-ai-brain-platform, T029).

``POST /api/v1/workspaces/{workspace_id}/chat`` answers a question from one
workspace's indexed knowledge and returns the contracts/api.md answer shape:
``outcome`` (ANSWERED/PARTIAL/ABSTAIN), the cited ``answer``, ``confidence``,
``evidence[]`` and the ``missing`` sources for PARTIAL/ABSTAIN.

Access is enforced by the workspace + role dependency from ``apps/api/deps.py``;
retrieval is scoped to the documents the caller may read in that workspace.
"""
from __future__ import annotations

import sqlite3
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from apps.api.deps import WorkspaceAccess, get_connection, require_permission
from src.chat.store import ChatStore, classify_outcome
from src.observability.context import get_request_id
from src.retrieval.pipeline import RetrievalPipeline
from src.security.audit import record_query_event
from src.security.workspaces import authorized_document_ids
from src.system.context import workspace_context
from src.workflows.stages import run_staged

router = APIRouter(prefix="/api/v1", tags=["platform-chat"])

_store = ChatStore()


class ChatRequest(BaseModel):
    """Request body per contracts/api.md: ``{query, conversation_id?, mode?}``."""

    query: str = Field(min_length=1)
    conversation_id: str | None = None
    mode: str | None = None


class EvidenceItem(BaseModel):
    """One cited evidence span (contracts/api.md ``evidence[]``)."""

    kind: Literal["document", "code", "database_row", "research_cell"] = "document"
    document_id: str = ""
    version: str = ""
    section: str = ""
    page: int | None = None
    score: float = 0.0


class ChatAnswer(BaseModel):
    """Answer response shape per contracts/api.md."""

    outcome: Literal["ANSWERED", "PARTIAL", "ABSTAIN"]
    answer: str
    confidence: float = 0.0
    evidence: list[EvidenceItem] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    trace_id: str


def get_pipeline() -> RetrievalPipeline:
    """The API's shared retrieval pipeline (index + chunks), built once per process.

    ``apps/api/main.py`` owns the cached pipeline; it is imported lazily because
    main imports this router at startup.
    """
    from apps.api.main import get_pipe
    return get_pipe()


def _evidence_item(event: dict, pipe: RetrievalPipeline) -> EvidenceItem:
    """Map a staged ``evidence`` event onto the contract Evidence shape."""
    chunk = pipe.by_id.get(event.get("source_id", ""), {})
    return EvidenceItem(
        kind="document",
        document_id=chunk.get("document_id") or "",
        version=(event.get("release") or chunk.get("autosar_release")
                 or chunk.get("version") or ""),
        section=event.get("section") or "",
        page=event.get("page"),
        score=round(float(event.get("relevance") or 0.0), 4),
    )


def _missing_for(outcome: str, query: str, complete: dict) -> list[str]:
    """Name what a PARTIAL/ABSTAIN answer is missing (contracts/api.md ``missing``)."""
    if outcome == "ANSWERED":
        return []
    if outcome == "ABSTAIN":
        return [f"indexed source covering: {query}"]
    coverage = complete.get("citation_coverage")
    if coverage is None:
        return [f"evidence covering every claim: {query}"]
    return [f"evidence for uncited claims (citation coverage {float(coverage):.0%})"]


def _resolve_conversation(body: ChatRequest, access: WorkspaceAccess) -> tuple[str, dict]:
    """Return the conversation id + prior state, or create one for this workspace."""
    if not body.conversation_id:
        created = _store.create(owner_user_id=access.user_id,
                                workspace_id=access.workspace_id)
        return created["id"], {}
    conv = _store.get(body.conversation_id)
    if not conv:
        raise HTTPException(404, "conversation not found")
    # Never leak another workspace's or user's conversation through the id.
    if conv.get("workspace_id") and conv["workspace_id"] != access.workspace_id:
        raise HTTPException(404, "conversation not found")
    if conv.get("owner_user_id") and conv["owner_user_id"] != access.user_id:
        raise HTTPException(403, "access denied")
    return body.conversation_id, conv


@router.post("/workspaces/{workspace_id}/chat", response_model=ChatAnswer)
def workspace_chat(
    workspace_id: str,
    body: ChatRequest,
    access: WorkspaceAccess = Depends(require_permission("conversation.read")),
    conn: sqlite3.Connection = Depends(get_connection),
    pipe: RetrievalPipeline = Depends(get_pipeline),
) -> ChatAnswer:
    """Ask a question inside one workspace and return a cited answer."""
    cid, conv = _resolve_conversation(body, access)
    slots = _store.get_slots(cid)
    if body.mode and body.mode != "auto":
        slots["mode"] = body.mode
    # The platform chat contract has three answer outcomes and no CLARIFY: when the
    # release/platform is unspecified the endpoint answers across versions (every
    # citation carries its version) instead of asking back like the interactive UI.
    slots["skip_clarify"] = True
    history = [{"role": m["role"], "content": m["content"]}
               for m in conv.get("messages", [])]
    _store.add_message(cid, "user", body.query)
    # One ``query`` audit event per request, recorded before generation so an
    # attempted query is on the trail even when answering fails (append-only).
    record_query_event(conn, workspace_id=workspace_id, actor=access.user_id,
                       object_ref=cid, metadata={"query": body.query[:200]})
    allowed_doc_ids = authorized_document_ids(conn, access.user_id, workspace_id,
                                              access.role)
    # Propagate the resolved workspace into the request context: retrieval's
    # workspace filter and graph expansion read it (FR-019, src/system/context.py).
    with workspace_context(workspace_id):
        events = list(run_staged(pipe, body.query, None, {}, slots, history=history,
                                 allowed_doc_ids=allowed_doc_ids))
    evidence = [_evidence_item(e, pipe) for e in events if e.get("event") == "evidence"]
    clarify = next((e for e in events if e.get("event") == "clarify"), None)
    complete = next((e for e in reversed(events) if e.get("event") == "complete"), None)
    if clarify is not None:
        # No contract CLARIFY outcome: asking back is a PARTIAL answer that
        # names the missing slots (release/platform/module).
        outcome = "PARTIAL"
        answer = clarify.get("question", "")
        confidence = 0.0
        missing = [str(m) for m in (clarify.get("missing") or [])]
    elif complete is not None:
        answer = complete.get("answer", "")
        # run_staged classifies the outcome under the answer contract (chunk-level
        # citations, exact-token guard); fall back to the text heuristic for older
        # event shapes.
        outcome = complete.get("outcome") or classify_outcome(
            answer, citation_coverage=complete.get("citation_coverage"))
        confidence = float(complete.get("confidence") or 0.0)
        missing = ([str(m) for m in complete.get("missing") or []]
                   or _missing_for(outcome, body.query, complete))
    else:
        outcome = "ABSTAIN"
        answer = "No answer was produced for this question."
        confidence = 0.0
        missing = [f"indexed source covering: {body.query}"]
    trace_id = get_request_id() or uuid.uuid4().hex
    _store.add_message(cid, "assistant", answer,
                       {"outcome": outcome, "confidence": confidence,
                        "trace_id": trace_id,
                        "evidence": [e.model_dump() for e in evidence]})
    return ChatAnswer(outcome=outcome, answer=answer, confidence=confidence,
                      evidence=evidence, missing=missing, trace_id=trace_id)
