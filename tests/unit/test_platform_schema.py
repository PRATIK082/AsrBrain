"""Unit tests for the platform schema models (spec 001-ai-brain-platform).

Covers construction of all 14 dataclasses, enum coercion, the single-object
rules enforced in ``__post_init__`` and the Source/Proposal state machines.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.schema.platform import (
    PROPOSAL_TRANSITIONS,
    SOURCE_TRANSITIONS,
    AuditEvent,
    Chunk,
    Connector,
    ConnectorFamily,
    Document,
    DomainPack,
    Entity,
    EntityKind,
    EvaluationCase,
    Evidence,
    EvidenceKind,
    Member,
    MemberRole,
    Proposal,
    ProposalKind,
    ProposalRisk,
    ProposalStatus,
    Relation,
    RelationKind,
    Source,
    SourceKind,
    SourceStatus,
    ToolCall,
    Workspace,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _source(**overrides) -> Source:
    values = dict(
        id="src-1",
        workspace_id="ws-1",
        kind=SourceKind.FILE,
        uri="file:///docs/a.md",
        content_hash="hash-a",
        version="1",
        owner="user-1",
        ingested_at=NOW,
    )
    values.update(overrides)
    return Source(**values)


def _proposal(**overrides) -> Proposal:
    values = dict(
        id="prop-1",
        workspace_id="ws-1",
        kind=ProposalKind.CODE_CHANGE,
        base_revision="rev-1",
        diff="--- a\n+++ b\n",
        impact={},
        tests=[],
        risk=ProposalRisk.LOW,
        audit_id="evt-1",
    )
    values.update(overrides)
    return Proposal(**values)


def test_construct_all_models() -> None:
    workspace = Workspace(id="ws-1", name="Workspace", created_at=NOW)
    member = Member(workspace_id="ws-1", user_id="user-1", role=MemberRole.VIEWER)
    source = _source()
    document = Document(
        id="doc-1",
        source_id="src-1",
        workspace_id="ws-1",
        title="Requirements",
        mime="text/markdown",
        content_hash="h",
    )
    chunk = Chunk(
        id="chk-1",
        document_id="doc-1",
        workspace_id="ws-1",
        ordinal=0,
        text="The controller shall limit the phase current.",
        content_hash="h",
        page=1,
    )
    entity = Entity(
        id="ent-1", workspace_id="ws-1", kind=EntityKind.REQUIREMENT, name="MTR-001"
    )
    relation = Relation(
        id="rel-1",
        workspace_id="ws-1",
        src_id="ent-1",
        dst_id="ent-2",
        kind=RelationKind.SATISFIES,
    )
    evidence = Evidence(
        id="ev-1",
        workspace_id="ws-1",
        kind=EvidenceKind.DOCUMENT,
        version="1.0",
        section="1.2",
        content_hash="h",
        score=0.9,
        document_id="doc-1",
        page=3,
    )
    connector = Connector(
        id="con-1",
        workspace_id="ws-1",
        family=ConnectorFamily.SQLITE,
        dsn_ref="secret://dsn",
        schema_cache={},
        introspected_at=NOW,
    )
    proposal = _proposal()
    tool_call = ToolCall(
        id="tc-1",
        workspace_id="ws-1",
        tool="search",
        args_hash="h",
        result_summary="3 hits",
        budget={"calls": 1},
        latency_ms=12,
        trace_id="trace-1",
    )
    pack = DomainPack(
        name="autosar", version="1.2.3", manifest={}, compatible_core=">=1.0"
    )
    case = EvaluationCase(
        id="case-1",
        question="What is MTR-001?",
        expected_evidence=[],
        checks={"citations": True},
        domain="autosar",
        capability="rag",
    )
    event = AuditEvent(
        id="evt-1",
        workspace_id="ws-1",
        actor="user-1",
        action="query",
        object_ref="conv-1",
        ts=NOW,
    )

    assert workspace.retention_days == 0
    assert member.role is MemberRole.VIEWER
    assert source.status is SourceStatus.PENDING
    assert document.metadata == {}
    assert chunk.section_path == []
    assert entity.properties == {}
    assert relation.kind is RelationKind.SATISFIES
    assert evidence.score == pytest.approx(0.9)
    assert connector.read_only is True
    assert proposal.status is ProposalStatus.DRAFT
    assert tool_call.latency_ms == 12
    assert pack.enabled is False
    assert case.capability == "rag"
    assert event.action == "query"


def test_enum_fields_accept_string_values() -> None:
    assert Member(workspace_id="ws-1", user_id="u", role="editor").role is MemberRole.EDITOR
    resolved = _source(kind="git", status="ready")
    assert resolved.kind is SourceKind.GIT
    assert resolved.status is SourceStatus.READY
    assert (
        Entity(id="e", workspace_id="ws-1", kind="document", name="n").kind
        is EntityKind.DOCUMENT
    )
    assert (
        Relation(id="r", workspace_id="ws-1", src_id="a", dst_id="b", kind="CALLS").kind
        is RelationKind.CALLS
    )
    assert (
        Evidence(
            id="e",
            workspace_id="ws-1",
            kind="code",
            version="1",
            section="s",
            content_hash="h",
            score=0.1,
        ).kind
        is EvidenceKind.CODE
    )
    assert (
        Connector(
            id="c",
            workspace_id="ws-1",
            family="sqlite",
            dsn_ref="d",
            schema_cache={},
            introspected_at=NOW,
        ).family
        is ConnectorFamily.SQLITE
    )
    changed = _proposal(kind="document_change", risk="high", status="pending_approval")
    assert changed.kind is ProposalKind.DOCUMENT_CHANGE
    assert changed.risk is ProposalRisk.HIGH
    assert changed.status is ProposalStatus.PENDING_APPROVAL


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (
            lambda: Member(workspace_id="ws-1", user_id="u", role="superuser"),
            "Member.role must be one of",
        ),
        (lambda: _source(kind="ftp"), "Source.kind must be one of"),
        (lambda: _source(status="unknown"), "Source.status must be one of"),
        (
            lambda: Entity(id="e", workspace_id="ws-1", kind="planet", name="n"),
            "Entity.kind must be one of",
        ),
        (
            lambda: Relation(
                id="r", workspace_id="ws-1", src_id="a", dst_id="b", kind="calls"
            ),
            "Relation.kind must be one of",
        ),
        (
            lambda: Evidence(
                id="e",
                workspace_id="ws-1",
                kind="video",
                version="1",
                section="s",
                content_hash="h",
                score=0.1,
            ),
            "Evidence.kind must be one of",
        ),
        (
            lambda: Connector(
                id="c",
                workspace_id="ws-1",
                family="ftp",
                dsn_ref="d",
                schema_cache={},
                introspected_at=NOW,
            ),
            "Connector.family must be one of",
        ),
        (lambda: _proposal(risk="critical"), "Proposal.risk must be one of"),
    ],
)
def test_enum_coercion_rejects_unknown_values(build, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build()


def test_workspace_validation() -> None:
    with pytest.raises(ValueError, match="name must be non-empty"):
        Workspace(id="ws-1", name="   ", created_at=NOW)
    with pytest.raises(ValueError, match="retention_days"):
        Workspace(id="ws-1", name="ws", created_at=NOW, retention_days=-1)


def test_chunk_requires_text_and_locator() -> None:
    with pytest.raises(ValueError, match="Chunk.text must be non-empty"):
        Chunk(
            id="c",
            document_id="d",
            workspace_id="ws-1",
            ordinal=0,
            text="   ",
            content_hash="h",
            page=1,
        )
    with pytest.raises(ValueError, match="Chunk needs a locator"):
        Chunk(
            id="c",
            document_id="d",
            workspace_id="ws-1",
            ordinal=0,
            text="hello",
            content_hash="h",
        )
    with pytest.raises(ValueError, match="Chunk.ordinal must be >= 0"):
        Chunk(
            id="c",
            document_id="d",
            workspace_id="ws-1",
            ordinal=-1,
            text="hello",
            content_hash="h",
            page=1,
        )


def test_chunk_accepts_page_or_structural_locator() -> None:
    page_chunk = Chunk(
        id="c1",
        document_id="d",
        workspace_id="ws-1",
        ordinal=0,
        text="hello",
        content_hash="h",
        page=2,
    )
    anchor_chunk = Chunk(
        id="c2",
        document_id="d",
        workspace_id="ws-1",
        ordinal=1,
        text="hello",
        content_hash="h",
        structural_anchor={"table": "T1", "row": 3},
    )
    assert page_chunk.page == 2
    assert anchor_chunk.structural_anchor == {"table": "T1", "row": 3}


def test_connector_is_always_read_only() -> None:
    with pytest.raises(ValueError, match="read_only must be True"):
        Connector(
            id="c",
            workspace_id="ws-1",
            family=ConnectorFamily.SQLITE,
            dsn_ref="d",
            schema_cache={},
            introspected_at=NOW,
            read_only=False,
        )
    assert (
        Connector(
            id="c",
            workspace_id="ws-1",
            family=ConnectorFamily.SQLITE,
            dsn_ref="d",
            schema_cache={},
            introspected_at=NOW,
        ).read_only
        is True
    )


def test_evidence_kind_specific_requirements() -> None:
    common = dict(
        id="ev-1",
        workspace_id="ws-1",
        version="1",
        section="s",
        content_hash="h",
        score=0.5,
    )
    with pytest.raises(ValueError, match="executed query"):
        Evidence(kind=EvidenceKind.DATABASE_ROW, **common)
    assert (
        Evidence(
            kind=EvidenceKind.DATABASE_ROW, query_text="SELECT 1", **common
        ).query_text
        == "SELECT 1"
    )
    with pytest.raises(ValueError, match="cell anchor"):
        Evidence(kind=EvidenceKind.RESEARCH_CELL, **common)
    cell = Evidence(kind=EvidenceKind.RESEARCH_CELL, result_ref={"row": 2}, **common)
    assert cell.result_ref == {"row": 2}


def test_source_transitions_cover_every_state() -> None:
    assert set(SOURCE_TRANSITIONS) == set(SourceStatus)


def test_source_transition_valid_path() -> None:
    source = _source()
    source.transition("ingesting")
    assert source.status is SourceStatus.INGESTING
    source.transition(SourceStatus.READY)
    assert source.status is SourceStatus.READY
    # An explicit re-index moves any settled state back to ingesting.
    source.transition(SourceStatus.INGESTING)
    source.transition(SourceStatus.PARTIAL)
    assert source.status is SourceStatus.PARTIAL
    source.transition(SourceStatus.INGESTING)
    source.transition(SourceStatus.FAILED)
    assert source.status is SourceStatus.FAILED
    source.transition(SourceStatus.INGESTING)
    source.transition(SourceStatus.READY)
    assert source.status is SourceStatus.READY
    # ``skipped`` has no inbound transition; a skipped source can only be re-indexed.
    skipped = _source(status=SourceStatus.SKIPPED)
    skipped.transition(SourceStatus.INGESTING)
    assert skipped.status is SourceStatus.INGESTING


def test_source_transition_invalid_path() -> None:
    source = _source()
    with pytest.raises(
        ValueError, match="invalid Source status transition: pending -> ready"
    ):
        source.transition(SourceStatus.READY)
    assert source.status is SourceStatus.PENDING
    source.transition(SourceStatus.INGESTING)
    with pytest.raises(
        ValueError, match="invalid Source status transition: ingesting -> skipped"
    ):
        source.transition(SourceStatus.SKIPPED)
    with pytest.raises(ValueError, match="Source.status must be one of"):
        source.transition("unknown")


def test_proposal_transitions_cover_every_status() -> None:
    assert set(PROPOSAL_TRANSITIONS) == set(ProposalStatus)


def test_proposal_approval_requires_approver_or_admin() -> None:
    proposal = _proposal()
    proposal.transition("pending_approval")
    with pytest.raises(ValueError, match="requires the acting role"):
        proposal.transition("approved")
    with pytest.raises(ValueError, match="only approver/admin"):
        proposal.transition("approved", actor_role=MemberRole.VIEWER)
    with pytest.raises(ValueError, match="only approver/admin"):
        proposal.transition("approved", actor_role="editor")
    proposal.transition("approved", actor_role=MemberRole.APPROVER)
    assert proposal.status is ProposalStatus.APPROVED
    proposal.transition("applied")
    assert proposal.status is ProposalStatus.APPLIED
    proposal.transition("rolled_back")
    assert proposal.status is ProposalStatus.ROLLED_BACK


def test_admin_can_approve_proposal() -> None:
    proposal = _proposal(status=ProposalStatus.PENDING_APPROVAL)
    proposal.transition("approved", actor_role="admin")
    assert proposal.status is ProposalStatus.APPROVED


def test_proposal_transition_invalid_path() -> None:
    proposal = _proposal()
    # The state machine is checked before the approval role.
    with pytest.raises(
        ValueError, match="invalid Proposal status transition: draft -> approved"
    ):
        proposal.transition("approved", actor_role=MemberRole.ADMIN)
    with pytest.raises(ValueError, match="invalid Proposal status transition"):
        proposal.transition("applied")


def test_rejected_proposal_is_terminal() -> None:
    proposal = _proposal(status=ProposalStatus.PENDING_APPROVAL)
    proposal.transition("rejected", actor_role=MemberRole.APPROVER)
    assert proposal.status is ProposalStatus.REJECTED
    assert PROPOSAL_TRANSITIONS[ProposalStatus.REJECTED] == frozenset()
    with pytest.raises(ValueError, match="invalid Proposal status transition"):
        proposal.transition("pending_approval")


def test_domain_pack_requires_semver() -> None:
    with pytest.raises(ValueError, match="must be semver"):
        DomainPack(name="p", version="1.2", manifest={}, compatible_core=">=1")
    pack = DomainPack(
        name="p", version="1.2.3-rc.1+build.5", manifest={}, compatible_core=">=1"
    )
    assert pack.version == "1.2.3-rc.1+build.5"


def test_evaluation_case_capability_closed_set() -> None:
    with pytest.raises(ValueError, match="capability must be one of"):
        EvaluationCase(
            id="case-1",
            question="q",
            expected_evidence=[],
            checks={},
            domain="autosar",
            capability="vision",
        )
