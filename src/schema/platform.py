"""Platform models for the AI Brain (spec 001-ai-brain-platform).

Dataclasses mirroring ``specs/001-ai-brain-platform/data-model.md``. This module
is pure schema: no database, network or secret access. Persistence and indexes
live in ``src/ingestion/migrations.py``.

Single-object rules are enforced in ``__post_init__``:

- enum fields accept only the values listed in the data model
- ``Workspace.name`` is non-empty and ``retention_days`` is non-negative
- ``Chunk`` always keeps a locator (``page`` or ``structural_anchor``)
- ``Connector.read_only`` is always true
- database ``Evidence`` keeps the executed query; research evidence keeps the
  cell anchor
- ``DomainPack.version`` is semver
- ``Source`` and ``Proposal`` follow their state machines (``transition``)

Aggregate rules (unique ``(workspace_id, content_hash)`` per Source, unique
``(document_id, ordinal)`` per Chunk, one role per (workspace, user), at least
one admin per workspace, same-workspace relation endpoints, every answer claim
mapped to Evidence) need workspace-wide state and are enforced by the
persistence and service layers.

Timestamps are UTC ISO-8601 ``datetime`` values.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

JsonObject = dict[str, Any]

SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


def _coerce_enum(value: Any, enum_type: type[Enum], field_name: str) -> Any:
    """Return ``value`` as an ``enum_type`` member, or raise a descriptive ValueError."""
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(value)
    except ValueError:
        allowed = ", ".join(str(member.value) for member in enum_type)
        raise ValueError(f"{field_name} must be one of: {allowed}") from None


# ---------------------------------------------------------------------------
# Enumerations (data-model.md "enum" fields)
# ---------------------------------------------------------------------------


class MemberRole(str, Enum):
    VIEWER = "viewer"
    EDITOR = "editor"
    APPROVER = "approver"
    ADMIN = "admin"


class SourceKind(str, Enum):
    FILE = "file"
    FOLDER = "folder"
    ARCHIVE = "archive"
    GIT = "git"
    URL = "url"
    DATABASE = "database"


class SourceStatus(str, Enum):
    PENDING = "pending"
    INGESTING = "ingesting"
    READY = "ready"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


class EntityKind(str, Enum):
    DOCUMENT = "document"
    REQUIREMENT = "requirement"
    SYMBOL = "symbol"
    MODULE = "module"
    TEST = "test"
    DB_SCHEMA = "db_schema"
    CONCEPT = "concept"


class RelationKind(str, Enum):
    DEFINES = "DEFINES"
    CALLS = "CALLS"
    IMPORTS = "IMPORTS"
    INHERITS = "INHERITS"
    REFERENCES = "REFERENCES"
    SATISFIES = "SATISFIES"
    RELATES_TO = "RELATES_TO"


class EvidenceKind(str, Enum):
    DOCUMENT = "document"
    CODE = "code"
    DATABASE_ROW = "database_row"
    RESEARCH_CELL = "research_cell"


class ConnectorFamily(str, Enum):
    POSTGRES = "postgres"
    MYSQL = "mysql"
    SQLSERVER = "sqlserver"
    ORACLE = "oracle"
    SQLITE = "sqlite"
    DUCKDB = "duckdb"
    QDRANT = "qdrant"
    MILVUS = "milvus"
    WEAVIATE = "weaviate"
    CHROMA = "chroma"
    NEO4J = "neo4j"
    MEMGRAPH = "memgraph"
    AGE = "age"
    ARANGODB = "arangodb"
    MONGODB = "mongodb"
    ELASTICSEARCH = "elasticsearch"
    OPENSEARCH = "opensearch"
    REDIS = "redis"
    SNOWFLAKE = "snowflake"
    BIGQUERY = "bigquery"
    DATABRICKS = "databricks"
    REDSHIFT = "redshift"
    ODBC = "odbc"


class ProposalKind(str, Enum):
    CODE_CHANGE = "code_change"
    DOCUMENT_CHANGE = "document_change"


class ProposalRisk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ProposalStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


# ---------------------------------------------------------------------------
# State machines and closed value sets from data-model.md
# ---------------------------------------------------------------------------

SOURCE_TRANSITIONS: dict[SourceStatus, frozenset[SourceStatus]] = {
    SourceStatus.PENDING: frozenset({SourceStatus.INGESTING}),
    SourceStatus.INGESTING: frozenset(
        {SourceStatus.READY, SourceStatus.PARTIAL, SourceStatus.FAILED}
    ),
    # any state -> ingesting on explicit re-index
    SourceStatus.READY: frozenset({SourceStatus.INGESTING}),
    SourceStatus.PARTIAL: frozenset({SourceStatus.INGESTING}),
    SourceStatus.FAILED: frozenset({SourceStatus.INGESTING}),
    SourceStatus.SKIPPED: frozenset({SourceStatus.INGESTING}),
}

PROPOSAL_TRANSITIONS: dict[ProposalStatus, frozenset[ProposalStatus]] = {
    ProposalStatus.DRAFT: frozenset({ProposalStatus.PENDING_APPROVAL}),
    ProposalStatus.PENDING_APPROVAL: frozenset(
        {ProposalStatus.APPROVED, ProposalStatus.REJECTED}
    ),
    ProposalStatus.APPROVED: frozenset({ProposalStatus.APPLIED, ProposalStatus.FAILED}),
    ProposalStatus.APPLIED: frozenset({ProposalStatus.ROLLED_BACK}),
    ProposalStatus.REJECTED: frozenset(),
    ProposalStatus.FAILED: frozenset(),
    ProposalStatus.ROLLED_BACK: frozenset(),
}

EVALUATION_CAPABILITIES = frozenset({"rag", "code", "database", "research", "proposal"})


# ---------------------------------------------------------------------------
# Workspace and access
# ---------------------------------------------------------------------------


@dataclass
class Workspace:
    """Tenant boundary owning members, sources, connectors, proposals and audit events."""

    id: str
    name: str
    created_at: datetime
    retention_days: int = 0
    compliance_profile: str = "none"
    settings: JsonObject = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Workspace.name must be non-empty")
        if self.retention_days < 0:
            raise ValueError("Workspace.retention_days must be >= 0 (0 = keep forever)")
        # compliance_profile must be "none" or a profile shipped by an enabled
        # domain pack; only the pack registry can verify that (workspace state).


@dataclass
class Member:
    """A user's role in a workspace (one role per workspace+user, changes audited)."""

    workspace_id: str
    user_id: str
    role: MemberRole

    def __post_init__(self) -> None:
        self.role = _coerce_enum(self.role, MemberRole, "Member.role")


# ---------------------------------------------------------------------------
# Knowledge ingestion
# ---------------------------------------------------------------------------


@dataclass
class Source:
    """An ingested origin. Re-ingesting the same content_hash is a no-op (FR-002).

    ``failed``/``skipped`` are expected to carry a reason in the ingestion log;
    the row itself stores only the status per data-model.md.
    """

    id: str
    workspace_id: str
    kind: SourceKind
    uri: str
    content_hash: str
    version: str
    owner: str
    ingested_at: datetime
    status: SourceStatus = SourceStatus.PENDING

    def __post_init__(self) -> None:
        self.kind = _coerce_enum(self.kind, SourceKind, "Source.kind")
        self.status = _coerce_enum(self.status, SourceStatus, "Source.status")

    def transition(self, status: SourceStatus | str) -> None:
        """Move through pending -> ingesting -> ready|partial|failed (re-index -> ingesting)."""
        current = _coerce_enum(self.status, SourceStatus, "Source.status")
        target = _coerce_enum(status, SourceStatus, "Source.status")
        if target not in SOURCE_TRANSITIONS[current]:
            raise ValueError(
                f"invalid Source status transition: {current.value} -> {target.value}"
            )
        self.status = target


@dataclass
class Document:
    id: str
    source_id: str
    workspace_id: str
    title: str
    mime: str
    content_hash: str
    version: str = ""
    metadata: JsonObject = field(default_factory=dict)


@dataclass
class Chunk:
    """A normalized text unit with page or structural provenance."""

    id: str
    document_id: str
    workspace_id: str
    ordinal: int
    text: str
    content_hash: str
    section_path: list[str] = field(default_factory=list)
    page: int | None = None
    structural_anchor: JsonObject | None = None
    embedding_ref: str | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Chunk.text must be non-empty")
        if self.ordinal < 0:
            raise ValueError("Chunk.ordinal must be >= 0")
        # data-model.md: "exactly one of page / structural_anchor may be null" -
        # enforced conservatively: a chunk always keeps at least one locator.
        if self.page is None and self.structural_anchor is None:
            raise ValueError("Chunk needs a locator: page or structural_anchor")


# ---------------------------------------------------------------------------
# Knowledge graph
# ---------------------------------------------------------------------------


@dataclass
class Entity:
    id: str
    workspace_id: str
    kind: EntityKind
    name: str
    properties: JsonObject = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = _coerce_enum(self.kind, EntityKind, "Entity.kind")


@dataclass
class Relation:
    """Directed edge; both endpoints must share the workspace (checked at write time)."""

    id: str
    workspace_id: str
    src_id: str
    dst_id: str
    kind: RelationKind
    properties: JsonObject = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = _coerce_enum(self.kind, RelationKind, "Relation.kind")


# ---------------------------------------------------------------------------
# Evidence and retrieval
# ---------------------------------------------------------------------------


@dataclass
class Evidence:
    """A citable retrieval result; every answer claim maps to at least one."""

    id: str
    workspace_id: str
    kind: EvidenceKind
    version: str
    section: str
    content_hash: str
    score: float
    document_id: str | None = None
    chunk_id: str | None = None
    query_text: str | None = None
    result_ref: Any = None
    page: int | None = None

    def __post_init__(self) -> None:
        self.kind = _coerce_enum(self.kind, EvidenceKind, "Evidence.kind")
        if self.kind is EvidenceKind.DATABASE_ROW and not self.query_text:
            raise ValueError("database evidence must include the executed query text")
        if self.kind is EvidenceKind.RESEARCH_CELL and self.result_ref is None:
            raise ValueError("research evidence must include the cell anchor (result_ref)")


@dataclass
class Connector:
    """A read-only external data connection; credentials are references only."""

    id: str
    workspace_id: str
    family: ConnectorFamily
    dsn_ref: str
    schema_cache: JsonObject
    introspected_at: datetime
    read_only: bool = True

    def __post_init__(self) -> None:
        self.family = _coerce_enum(self.family, ConnectorFamily, "Connector.family")
        if not self.read_only:
            raise ValueError("Connector.read_only must be True (enforced)")


# ---------------------------------------------------------------------------
# Agentic action
# ---------------------------------------------------------------------------


@dataclass
class Proposal:
    """A reversible change proposal gated by human approval."""

    id: str
    workspace_id: str
    kind: ProposalKind
    base_revision: str
    diff: str
    impact: JsonObject
    tests: Any
    risk: ProposalRisk
    audit_id: str
    status: ProposalStatus = ProposalStatus.DRAFT
    approver: str | None = None
    applied_branch: str | None = None

    def __post_init__(self) -> None:
        self.kind = _coerce_enum(self.kind, ProposalKind, "Proposal.kind")
        self.risk = _coerce_enum(self.risk, ProposalRisk, "Proposal.risk")
        self.status = _coerce_enum(self.status, ProposalStatus, "Proposal.status")

    def transition(
        self,
        status: ProposalStatus | str,
        *,
        actor_role: MemberRole | str | None = None,
    ) -> None:
        """Apply an allowed status change; approval requires an approver/admin role.

        A rejection leaves the workspace unchanged (no diff is applied).
        """
        current = _coerce_enum(self.status, ProposalStatus, "Proposal.status")
        target = _coerce_enum(status, ProposalStatus, "Proposal.status")
        if target not in PROPOSAL_TRANSITIONS[current]:
            raise ValueError(
                f"invalid Proposal status transition: {current.value} -> {target.value}"
            )
        if target is ProposalStatus.APPROVED:
            if actor_role is None:
                raise ValueError("approving a Proposal requires the acting role")
            role = _coerce_enum(actor_role, MemberRole, "Member.role")
            if role not in (MemberRole.APPROVER, MemberRole.ADMIN):
                raise ValueError(
                    f"only approver/admin may approve a Proposal, not {role.value}"
                )
        self.status = target


@dataclass
class ToolCall:
    """One agent tool invocation; arguments are hashed, never stored raw."""

    id: str
    workspace_id: str
    tool: str
    args_hash: str
    result_summary: str
    budget: JsonObject
    latency_ms: int
    trace_id: str


# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------


@dataclass
class DomainPack:
    """A versioned domain plugin (PK: name + version); enabled per workspace."""

    name: str
    version: str
    manifest: JsonObject
    compatible_core: str
    enabled: bool = False

    def __post_init__(self) -> None:
        if not SEMVER_PATTERN.match(self.version):
            raise ValueError(f"DomainPack.version must be semver, got {self.version!r}")


@dataclass
class EvaluationCase:
    """A golden evaluation case (global, not workspace scoped)."""

    id: str
    question: str
    expected_evidence: Any
    checks: JsonObject
    domain: str
    capability: str

    def __post_init__(self) -> None:
        if self.capability not in EVALUATION_CAPABILITIES:
            allowed = ", ".join(sorted(EVALUATION_CAPABILITIES))
            raise ValueError(f"EvaluationCase.capability must be one of: {allowed}")


@dataclass
class AuditEvent:
    """An append-only audit record (action is open-ended, e.g. query/ingest/approve)."""

    id: str
    workspace_id: str
    actor: str
    action: str
    object_ref: str
    ts: datetime
