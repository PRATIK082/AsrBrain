"""Versioned, reversible migrations for the canonical SQLite store.

History: the store was created by inline ``CREATE TABLE IF NOT EXISTS`` + ``INSERT OR
REPLACE`` with no version tracking, no provenance on records, and rollback by "restore the
file you remembered to copy". This module replaces that with:

* ``schema_version`` table (mirrored in ``PRAGMA user_version``) — every DDL change is a
  numbered, idempotent migration.
* ``ingest_runs`` table — every write belongs to a run (``snapshot_id``), so citations can
  name the exact ingest that produced a chunk.
* additive-only DDL — ``ALTER TABLE ... ADD COLUMN`` never rewrites user data, so each
  migration is reversible by restoring the pre-migration backup (see
  ``scripts/backup_canonical.bat`` — back up before any migration).

Version history:
* v1 — legacy schema as created by ``src/ingestion/pipeline.py::SCHEMA`` (documents,
  chunks, tables, figures, 10/20/10/12 columns, no provenance).
* v2 — provenance + run tracking: ``schema_version`` + ``ingest_runs`` tables and the new
  nullable columns on all four evidence tables. All nullable, so old writers keep working
  until they are switched (writers use explicit column lists, which work on both shapes).
* v10 — platform tables for the multi-domain engineering brain (spec
  001-ai-brain-platform): members/sources/entities/relations/evidence/connectors/
  proposals/tool_calls/domain_packs/workspace_packs/evaluation_cases plus additive
  columns on workspaces/documents/chunks/audit_events.
* v11 (current) — ``trace_links.workspace_id`` so graph rebuilds delete only their
  own workspace's trace links. Nullable: legacy rows belong to the default
  workspace. ``migrate()`` stays up-only; ``rollback()`` is the explicit down path
  (``MIGRATION_V11_DOWN`` then ``MIGRATION_V10_DOWN``).
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import uuid
from datetime import datetime, timezone

BASELINE_VERSION = 1
CURRENT_VERSION = 11

# Evidence-id layout written by the v1 pipeline: tbl-doc-<12hex>-<page>-<n>
_EVIDENCE_RE = re.compile(r"^(tbl|fig)-(doc-[0-9a-f]{12})-(\d+)-(\d+)$")

MIGRATION_V2 = [
    """CREATE TABLE IF NOT EXISTS schema_version(
        version INTEGER PRIMARY KEY, applied_at TEXT, note TEXT)""",
    """CREATE TABLE IF NOT EXISTS ingest_runs(
        snapshot_id TEXT PRIMARY KEY, started_at TEXT, pipeline_version TEXT,
        parser_name TEXT, parser_version TEXT, config_hash TEXT,
        source_fingerprint TEXT, status TEXT)""",
    "ALTER TABLE documents ADD COLUMN snapshot_id TEXT",
    "ALTER TABLE documents ADD COLUMN content_hash TEXT",
    "ALTER TABLE documents ADD COLUMN supersedes_doc_id TEXT",
    "ALTER TABLE documents ADD COLUMN created_by TEXT",
    "ALTER TABLE documents ADD COLUMN confidence REAL",
    "ALTER TABLE chunks ADD COLUMN snapshot_id TEXT",
    "ALTER TABLE chunks ADD COLUMN content_hash TEXT",
    "ALTER TABLE chunks ADD COLUMN created_by TEXT",
    "ALTER TABLE chunks ADD COLUMN confidence REAL",
    "ALTER TABLE chunks ADD COLUMN char_start INT",
    "ALTER TABLE chunks ADD COLUMN char_end INT",
    "ALTER TABLE chunks ADD COLUMN printed_page TEXT",
    "ALTER TABLE chunks ADD COLUMN line_start INT",
    "ALTER TABLE chunks ADD COLUMN line_end INT",
    "ALTER TABLE tables ADD COLUMN chunk_id TEXT",
    "ALTER TABLE tables ADD COLUMN snapshot_id TEXT",
    "ALTER TABLE tables ADD COLUMN content_hash TEXT",
    "ALTER TABLE tables ADD COLUMN created_by TEXT",
    "ALTER TABLE tables ADD COLUMN confidence REAL",
    "ALTER TABLE figures ADD COLUMN chunk_id TEXT",
    "ALTER TABLE figures ADD COLUMN snapshot_id TEXT",
    "ALTER TABLE figures ADD COLUMN content_hash TEXT",
    "ALTER TABLE figures ADD COLUMN created_by TEXT",
    "ALTER TABLE figures ADD COLUMN confidence REAL",
]


MIGRATION_V3 = [
    # Knowledge-graph store (Phase 4, G1). Same contract as the reference
    # data/graph/graph.db census (nodes/edges/trace_links), plus the v2 provenance
    # tuple on every row. Deterministic ids (see src/graph/build.py) make rebuilds
    # idempotent: same content -> same id -> INSERT OR REPLACE refreshes in place.
    """CREATE TABLE IF NOT EXISTS graph_nodes(
        node_id TEXT PRIMARY KEY, type TEXT, label TEXT, properties TEXT,
        degree INT DEFAULT 0, community TEXT, source TEXT,
        snapshot_id TEXT, content_hash TEXT, created_by TEXT, confidence REAL)""",
    """CREATE TABLE IF NOT EXISTS graph_edges(
        edge_id TEXT PRIMARY KEY, src TEXT, dst TEXT, rel TEXT, weight REAL,
        confidence REAL, is_inferred INT DEFAULT 0, inference_method TEXT,
        provenance TEXT,
        snapshot_id TEXT, content_hash TEXT, created_by TEXT)""",
    """CREATE TABLE IF NOT EXISTS trace_links(
        link_id TEXT PRIMARY KEY, source_type TEXT, source_id TEXT,
        target_type TEXT, target_id TEXT, link_type TEXT, confidence REAL,
        evidence TEXT, is_inferred INT DEFAULT 0,
        snapshot_id TEXT, created_by TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_graph_edges_src ON graph_edges(src)",
    "CREATE INDEX IF NOT EXISTS idx_graph_edges_dst ON graph_edges(dst)",
    "CREATE INDEX IF NOT EXISTS idx_graph_edges_rel ON graph_edges(rel)",
    "CREATE INDEX IF NOT EXISTS idx_graph_nodes_type ON graph_nodes(type)",
    "CREATE INDEX IF NOT EXISTS idx_trace_links_source ON trace_links(source_id)",
    "CREATE INDEX IF NOT EXISTS idx_trace_links_target ON trace_links(target_id)",
]


MIGRATION_V6 = [
    """CREATE TABLE IF NOT EXISTS pipeline_configs(
        config_id TEXT PRIMARY KEY, version INT NOT NULL, config_json TEXT NOT NULL,
        created_by TEXT, created_at TEXT, active INT DEFAULT 0, note TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_pipeline_configs_version ON pipeline_configs(version)",
    "CREATE INDEX IF NOT EXISTS idx_pipeline_configs_active ON pipeline_configs(active)",
]


MIGRATION_V7 = [
    """CREATE TABLE IF NOT EXISTS test_runs(
        run_id TEXT PRIMARY KEY, name TEXT, created_by TEXT, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS test_results(
        result_id TEXT PRIMARY KEY, run_id TEXT, test_case_id TEXT, requirement_id TEXT,
        module TEXT, status TEXT NOT NULL, message TEXT, created_at TEXT,
        FOREIGN KEY (run_id) REFERENCES test_runs(run_id))""",
    "CREATE INDEX IF NOT EXISTS idx_test_results_run ON test_results(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_test_results_req ON test_results(requirement_id)",
    "CREATE INDEX IF NOT EXISTS idx_test_results_status ON test_results(status)",
    """CREATE TABLE IF NOT EXISTS defects(
        defect_id TEXT PRIMARY KEY, title TEXT NOT NULL, requirement_id TEXT,
        severity TEXT, status TEXT DEFAULT 'open', created_by TEXT, created_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_defects_req ON defects(requirement_id)",
    """CREATE TABLE IF NOT EXISTS safety_goals(
        goal_id TEXT PRIMARY KEY, asil TEXT, description TEXT, requirement_id TEXT,
        created_by TEXT, created_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_safety_goals_req ON safety_goals(requirement_id)",
    """CREATE TABLE IF NOT EXISTS model_usage(
        usage_id TEXT PRIMARY KEY, model TEXT, kind TEXT, latency_ms REAL,
        prompt_chars INT, created_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_model_usage_model ON model_usage(model)",
]


MIGRATION_V5 = [
    """CREATE TABLE IF NOT EXISTS model_providers(
        provider_id TEXT PRIMARY KEY, workspace_id TEXT, name TEXT NOT NULL,
        kind TEXT NOT NULL, task TEXT NOT NULL, base_url TEXT, model TEXT,
        api_key_env TEXT, timeout_s REAL DEFAULT 120.0,
        data_transfer_policy TEXT DEFAULT 'local_only', enabled INT DEFAULT 1,
        created_at TEXT, updated_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_model_providers_workspace ON model_providers(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_model_providers_task ON model_providers(task)",
]


MIGRATION_V4 = [
    # Slice 1: authentication, authorization, and collection scoping.
    """CREATE TABLE IF NOT EXISTS users(
        user_id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, display_name TEXT,
        password_hash TEXT NOT NULL, status TEXT DEFAULT 'active',
        created_at TEXT, last_login_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS workspaces(
        workspace_id TEXT PRIMARY KEY, name TEXT NOT NULL, slug TEXT UNIQUE,
        created_by TEXT, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS workspace_memberships(
        user_id TEXT NOT NULL, workspace_id TEXT NOT NULL, role TEXT NOT NULL,
        created_at TEXT, created_by TEXT,
        PRIMARY KEY (user_id, workspace_id),
        FOREIGN KEY (user_id) REFERENCES users(user_id),
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    """CREATE TABLE IF NOT EXISTS collections(
        collection_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, name TEXT NOT NULL,
        description TEXT, visibility TEXT DEFAULT 'private', owner_id TEXT,
        created_at TEXT, updated_at TEXT,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id),
        FOREIGN KEY (owner_id) REFERENCES users(user_id))""",
    """CREATE TABLE IF NOT EXISTS collection_documents(
        collection_id TEXT NOT NULL, document_id TEXT NOT NULL, added_by TEXT,
        added_at TEXT,
        PRIMARY KEY (collection_id, document_id),
        FOREIGN KEY (collection_id) REFERENCES collections(collection_id))""",
    """CREATE TABLE IF NOT EXISTS user_sessions(
        session_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, token_hash TEXT NOT NULL,
        created_at TEXT, expires_at TEXT, last_seen_at TEXT, revoked_at TEXT,
        user_agent TEXT, ip TEXT,
        FOREIGN KEY (user_id) REFERENCES users(user_id))""",
    """CREATE TABLE IF NOT EXISTS audit_events(
        event_id TEXT PRIMARY KEY, workspace_id TEXT, actor_user_id TEXT,
        action TEXT NOT NULL, target_type TEXT, target_id TEXT,
        metadata_json TEXT DEFAULT '{}', created_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_workspace_memberships_user ON workspace_memberships(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_workspace_memberships_workspace ON workspace_memberships(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_collections_workspace ON collections(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_collection_documents_doc ON collection_documents(document_id)",
    "CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_user_sessions_token ON user_sessions(token_hash)",
    "CREATE INDEX IF NOT EXISTS idx_audit_events_workspace ON audit_events(workspace_id)",
    "ALTER TABLE documents ADD COLUMN owner_user_id TEXT",
    "ALTER TABLE documents ADD COLUMN workspace_id TEXT",
    "ALTER TABLE documents ADD COLUMN classification TEXT",
]


MIGRATION_V8 = [
    """CREATE TABLE IF NOT EXISTS oidc_providers(
        provider_id TEXT PRIMARY KEY, name TEXT NOT NULL, issuer TEXT NOT NULL,
        client_id TEXT NOT NULL, client_secret_env TEXT, redirect_uri TEXT NOT NULL,
        scopes TEXT DEFAULT 'openid profile email', enabled INT DEFAULT 1,
        created_by TEXT, created_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_oidc_providers_enabled ON oidc_providers(enabled)",
    """CREATE TABLE IF NOT EXISTS oidc_login_states(
        state TEXT PRIMARY KEY, provider_id TEXT NOT NULL, code_verifier TEXT NOT NULL,
        nonce TEXT NOT NULL, redirect_to TEXT, created_at TEXT, expires_at TEXT,
        FOREIGN KEY (provider_id) REFERENCES oidc_providers(provider_id))""",
    "CREATE INDEX IF NOT EXISTS idx_oidc_login_states_provider ON oidc_login_states(provider_id)",
]


MIGRATION_V9 = [
    "ALTER TABLE documents ADD COLUMN asil TEXT",
    "ALTER TABLE chunks ADD COLUMN asil TEXT",
    "CREATE INDEX IF NOT EXISTS idx_chunks_asil ON chunks(asil)",
]


# v10: platform tables for the multi-domain engineering brain (spec
# 001-ai-brain-platform, T013), shaped by specs/001-ai-brain-platform/data-model.md.
# Additive only: tables that predate the platform (workspaces, documents, chunks,
# audit_events) are extended with ALTER TABLE, everything else is
# CREATE ... IF NOT EXISTS. The matching down path is MIGRATION_V10_DOWN.
MIGRATION_V10 = [
    # Workspace: platform fields on the auth-slice table (v4).
    "ALTER TABLE workspaces ADD COLUMN retention_days INT DEFAULT 0",
    "ALTER TABLE workspaces ADD COLUMN compliance_profile TEXT DEFAULT 'none'",
    "ALTER TABLE workspaces ADD COLUMN settings TEXT",
    # Member: one role per (workspace, user). The auth slice keeps using
    # workspace_memberships until it is switched over.
    """CREATE TABLE IF NOT EXISTS members(
        workspace_id TEXT NOT NULL, user_id TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'viewer',
        PRIMARY KEY (workspace_id, user_id),
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    # Source: re-ingestion with the same content_hash is a no-op (FR-002).
    """CREATE TABLE IF NOT EXISTS sources(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL,
        uri TEXT NOT NULL, content_hash TEXT, version TEXT, owner TEXT,
        ingested_at TEXT, status TEXT DEFAULT 'pending',
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    # Document: platform fields on the canonical documents table.
    "ALTER TABLE documents ADD COLUMN source_id TEXT",
    "ALTER TABLE documents ADD COLUMN version TEXT",
    "ALTER TABLE documents ADD COLUMN mime TEXT",
    "ALTER TABLE documents ADD COLUMN metadata TEXT",
    # Chunk: platform fields on the canonical chunks table.
    "ALTER TABLE chunks ADD COLUMN workspace_id TEXT",
    "ALTER TABLE chunks ADD COLUMN ordinal INT",
    "ALTER TABLE chunks ADD COLUMN section_path TEXT",
    "ALTER TABLE chunks ADD COLUMN page INT",
    "ALTER TABLE chunks ADD COLUMN structural_anchor TEXT",
    "ALTER TABLE chunks ADD COLUMN embedding_ref TEXT",
    # Entity / Relation: workspace-scoped knowledge graph.
    """CREATE TABLE IF NOT EXISTS entities(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL,
        name TEXT NOT NULL, properties TEXT,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    """CREATE TABLE IF NOT EXISTS relations(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, src_id TEXT NOT NULL,
        dst_id TEXT NOT NULL, kind TEXT NOT NULL, properties TEXT,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id),
        FOREIGN KEY (src_id) REFERENCES entities(id),
        FOREIGN KEY (dst_id) REFERENCES entities(id))""",
    # Evidence: one row per cited retrieval result.
    """CREATE TABLE IF NOT EXISTS evidence(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL,
        document_id TEXT, chunk_id TEXT, query_text TEXT, result_ref TEXT,
        version TEXT, section TEXT, page INT, content_hash TEXT, score REAL,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    # Connector: read-only database/vector-store access, credentials by reference.
    """CREATE TABLE IF NOT EXISTS connectors(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, family TEXT NOT NULL,
        dsn_ref TEXT NOT NULL, read_only INT NOT NULL DEFAULT 1,
        schema_cache TEXT, introspected_at TEXT,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    # Proposal: human-approved change with impact, tests and rollback info.
    """CREATE TABLE IF NOT EXISTS proposals(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL,
        base_revision TEXT, diff TEXT, impact TEXT, tests TEXT, risk TEXT,
        status TEXT DEFAULT 'draft', approver TEXT, applied_branch TEXT,
        audit_id TEXT,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    # ToolCall / Trace.
    """CREATE TABLE IF NOT EXISTS tool_calls(
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, tool TEXT NOT NULL,
        args_hash TEXT, result_summary TEXT, budget TEXT, latency_ms INT,
        trace_id TEXT,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id))""",
    # DomainPack catalog (global) and the per-workspace enable join.
    """CREATE TABLE IF NOT EXISTS domain_packs(
        name TEXT NOT NULL, version TEXT NOT NULL, manifest TEXT,
        compatible_core TEXT, PRIMARY KEY (name, version))""",
    """CREATE TABLE IF NOT EXISTS workspace_packs(
        workspace_id TEXT NOT NULL, pack_name TEXT NOT NULL,
        pack_version TEXT NOT NULL, enabled INT DEFAULT 1,
        PRIMARY KEY (workspace_id, pack_name, pack_version),
        FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id),
        FOREIGN KEY (pack_name, pack_version)
            REFERENCES domain_packs(name, version))""",
    # EvaluationCase: global golden-set case (not workspace-scoped).
    """CREATE TABLE IF NOT EXISTS evaluation_cases(
        id TEXT PRIMARY KEY, question TEXT NOT NULL, expected_evidence TEXT,
        checks TEXT, domain TEXT, capability TEXT)""",
    # AuditEvent: platform fields on the auth-slice audit table.
    "ALTER TABLE audit_events ADD COLUMN actor TEXT",
    "ALTER TABLE audit_events ADD COLUMN object_ref TEXT",
    "ALTER TABLE audit_events ADD COLUMN ts TEXT",
    # Indexes (data-model.md "Indexes"): workspace_id on every workspace-scoped
    # table, canonical uniqueness, graph lookup, audit timeline. domain_packs and
    # evaluation_cases are global by design and carry no workspace_id.
    "CREATE INDEX IF NOT EXISTS idx_members_workspace ON members(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_sources_workspace ON sources(workspace_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_sources_workspace_content_hash "
    "ON sources(workspace_id, content_hash)",
    "CREATE INDEX IF NOT EXISTS idx_documents_workspace ON documents(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_id)",
    "CREATE INDEX IF NOT EXISTS idx_chunks_workspace ON chunks(workspace_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_chunks_document_ordinal "
    "ON chunks(document_id, ordinal)",
    "CREATE INDEX IF NOT EXISTS idx_entities_workspace ON entities(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_entities_workspace_kind_name "
    "ON entities(workspace_id, kind, name)",
    "CREATE INDEX IF NOT EXISTS idx_relations_workspace ON relations(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_relations_workspace_src_kind "
    "ON relations(workspace_id, src_id, kind)",
    "CREATE INDEX IF NOT EXISTS idx_evidence_workspace ON evidence(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_connectors_workspace ON connectors(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_proposals_workspace ON proposals(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_tool_calls_workspace ON tool_calls(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_workspace_packs_workspace "
    "ON workspace_packs(workspace_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_events_workspace_ts "
    "ON audit_events(workspace_id, ts)",
]


# Down path for v10, executed only by rollback() in reverse of MIGRATION_V10.
# This is the only place in the module that drops anything.
MIGRATION_V10_DOWN = [
    "DROP INDEX IF EXISTS idx_audit_events_workspace_ts",
    "DROP INDEX IF EXISTS idx_workspace_packs_workspace",
    "DROP INDEX IF EXISTS idx_tool_calls_workspace",
    "DROP INDEX IF EXISTS idx_proposals_workspace",
    "DROP INDEX IF EXISTS idx_connectors_workspace",
    "DROP INDEX IF EXISTS idx_evidence_workspace",
    "DROP INDEX IF EXISTS idx_relations_workspace_src_kind",
    "DROP INDEX IF EXISTS idx_relations_workspace",
    "DROP INDEX IF EXISTS idx_entities_workspace_kind_name",
    "DROP INDEX IF EXISTS idx_entities_workspace",
    "DROP INDEX IF EXISTS uq_chunks_document_ordinal",
    "DROP INDEX IF EXISTS idx_chunks_workspace",
    "DROP INDEX IF EXISTS idx_documents_source",
    "DROP INDEX IF EXISTS idx_documents_workspace",
    "DROP INDEX IF EXISTS uq_sources_workspace_content_hash",
    "DROP INDEX IF EXISTS idx_sources_workspace",
    "DROP INDEX IF EXISTS idx_members_workspace",
    "DROP TABLE IF EXISTS evaluation_cases",
    "DROP TABLE IF EXISTS workspace_packs",
    "DROP TABLE IF EXISTS domain_packs",
    "DROP TABLE IF EXISTS tool_calls",
    "DROP TABLE IF EXISTS proposals",
    "DROP TABLE IF EXISTS connectors",
    "DROP TABLE IF EXISTS evidence",
    "DROP TABLE IF EXISTS relations",
    "DROP TABLE IF EXISTS entities",
    "DROP TABLE IF EXISTS sources",
    "DROP TABLE IF EXISTS members",
    "ALTER TABLE audit_events DROP COLUMN ts",
    "ALTER TABLE audit_events DROP COLUMN object_ref",
    "ALTER TABLE audit_events DROP COLUMN actor",
    "ALTER TABLE chunks DROP COLUMN embedding_ref",
    "ALTER TABLE chunks DROP COLUMN structural_anchor",
    "ALTER TABLE chunks DROP COLUMN page",
    "ALTER TABLE chunks DROP COLUMN section_path",
    "ALTER TABLE chunks DROP COLUMN ordinal",
    "ALTER TABLE chunks DROP COLUMN workspace_id",
    "ALTER TABLE documents DROP COLUMN metadata",
    "ALTER TABLE documents DROP COLUMN mime",
    "ALTER TABLE documents DROP COLUMN version",
    "ALTER TABLE documents DROP COLUMN source_id",
    "ALTER TABLE workspaces DROP COLUMN settings",
    "ALTER TABLE workspaces DROP COLUMN compliance_profile",
    "ALTER TABLE workspaces DROP COLUMN retention_days",
]


# v11: workspace scope on trace_links (graph isolation, spec 001 FR-019). The
# column is nullable: rows written before this migration have no workspace and
# belong to the deployment default workspace (same COALESCE convention as the
# graph_nodes/graph_edges JSON payloads). Additive only, so the down path is a
# plain column drop (MIGRATION_V11_DOWN).
MIGRATION_V11 = [
    "ALTER TABLE trace_links ADD COLUMN workspace_id TEXT",
    "CREATE INDEX IF NOT EXISTS idx_trace_links_workspace ON trace_links(workspace_id)",
]


MIGRATION_V11_DOWN = [
    "DROP INDEX IF EXISTS idx_trace_links_workspace",
    "ALTER TABLE trace_links DROP COLUMN workspace_id",
]


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    except Exception:
        return set()


def get_schema_version(conn: sqlite3.Connection) -> int:
    """0 = fresh/unknown, 1 = legacy tables without version tracking, 2+ = migrated."""
    try:
        rows = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        if rows and rows[0]:
            return int(rows[0])
    except Exception:
        pass
    try:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    except Exception:
        return 0
    if {"documents", "chunks"} <= names:
        return BASELINE_VERSION
    return 0


def _record_version(conn: sqlite3.Connection, version: int, note: str) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version("
                 "version INTEGER PRIMARY KEY, applied_at TEXT, note TEXT)")
    conn.execute("INSERT OR REPLACE INTO schema_version VALUES (?,?,?)",
                 (version, datetime.now(timezone.utc).isoformat(), note))
    try:
        conn.execute(f"PRAGMA user_version={version}")
    except Exception:
        pass


def migrate(conn: sqlite3.Connection, target: int = CURRENT_VERSION) -> int:
    """Idempotent: bring the store to ``target``. Safe to call on every writer open."""
    version = get_schema_version(conn)
    if version >= target:
        return version
    if version == 0:
        # Fresh database: lay the legacy baseline first so v1-shaped readers still work.
        from .pipeline import SCHEMA
        conn.executescript(SCHEMA)
        _record_version(conn, BASELINE_VERSION, "legacy baseline applied by migrator")
        version = BASELINE_VERSION
    if version < 2 <= target:
        for stmt in MIGRATION_V2:
            m = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
            if m and m.group(2) in _columns(conn, m.group(1)):
                continue
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 2, "provenance + ingest_runs (additive, nullable)")
        version = 2
    if version < 3 <= target:
        for stmt in MIGRATION_V3:
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 3, "knowledge-graph store (additive tables + indexes)")
        version = 3
    if version < 4 <= target:
        for stmt in MIGRATION_V4:
            m = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
            if m and m.group(2) in _columns(conn, m.group(1)):
                continue
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 4, "auth, workspaces, collections, audit (Slice 1)")
        version = 4
    if version < 5 <= target:
        for stmt in MIGRATION_V5:
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 5, "model provider registry (Slice 3)")
        version = 5
    if version < 6 <= target:
        for stmt in MIGRATION_V6:
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 6, "pipeline config versioning (Slice 4)")
        version = 6
    if version < 7 <= target:
        for stmt in MIGRATION_V7:
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 7, "test results, defects, safety goals (P2)")
        version = 7
    if version < 8 <= target:
        for stmt in MIGRATION_V8:
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 8, "OIDC provider configuration and login state")
        version = 8
    if version < 9 <= target:
        for stmt in MIGRATION_V9:
            m = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
            if m and m.group(2) in _columns(conn, m.group(1)):
                continue
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 9, "ASIL metadata columns")
        version = 9
    if version < 10 <= target:
        for stmt in MIGRATION_V10:
            m = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
            if m and m.group(2) in _columns(conn, m.group(1)):
                continue
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 10, "platform tables + workspace indexes (001-ai-brain-platform)")
        version = 10
    if version < 11 <= target:
        for stmt in MIGRATION_V11:
            m = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
            if m and m.group(2) in _columns(conn, m.group(1)):
                continue
            conn.execute(stmt)
        conn.commit()
        _record_version(conn, 11, "trace_links workspace scope (graph isolation)")
        version = 11
    conn.commit()
    return version


def _run_down(conn: sqlite3.Connection, statements: list[str]) -> None:
    for stmt in statements:
        m = re.match(r"ALTER TABLE (\w+) DROP COLUMN (\w+)", stmt)
        if m and m.group(2) not in _columns(conn, m.group(1)):
            continue
        conn.execute(stmt)


def rollback(conn: sqlite3.Connection, target: int = 9) -> int:
    """Explicit down path for the platform migrations (v11 -> v10 -> v9).

    ``migrate()`` is up-only; older versions are reversed by restoring the
    pre-migration backup (see ``scripts/backup_canonical.bat``). This function runs
    ``MIGRATION_V11_DOWN``/``MIGRATION_V10_DOWN`` and is the only place in the module
    that drops objects, so nothing destructive happens without an explicit call.
    """
    version = get_schema_version(conn)
    if version <= target:
        return version
    if version == 11 and target in (9, 10):
        _run_down(conn, MIGRATION_V11_DOWN)
        conn.execute("DELETE FROM schema_version WHERE version=11")
        try:
            conn.execute("PRAGMA user_version=10")
        except Exception:
            pass
        conn.commit()
        version = 10
    if version == 10 and target == 9:
        _run_down(conn, MIGRATION_V10_DOWN)
        conn.execute("DELETE FROM schema_version WHERE version=10")
        try:
            conn.execute("PRAGMA user_version=9")
        except Exception:
            pass
        conn.commit()
        version = 9
    if version != target:
        raise ValueError(f"no down path from v{version} to v{target}: restore a backup")
    return version


def new_run(conn: sqlite3.Connection, pipeline_version: str = "",
            parser_name: str = "", parser_version: str = "",
            config_hash: str = "", source_fingerprint: str = "") -> str:
    """Open an ingest run and return its snapshot_id. Every row written afterwards tags it."""
    snapshot_id = "run-" + uuid.uuid4().hex[:12]
    migrate(conn)
    conn.execute("INSERT INTO ingest_runs VALUES (?,?,?,?,?,?,?,?)",
                 (snapshot_id, datetime.now(timezone.utc).isoformat(), pipeline_version,
                  parser_name, parser_version, config_hash, source_fingerprint, "open"))
    conn.commit()
    return snapshot_id


def close_run(conn: sqlite3.Connection, snapshot_id: str, status: str = "complete") -> None:
    conn.execute("UPDATE ingest_runs SET status=? WHERE snapshot_id=?", (status, snapshot_id))
    conn.commit()


def content_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:32]


def backfill(conn: sqlite3.Connection, pipeline_version: str = "") -> dict:
    """M3: tag every pre-provenance row with the legacy baseline run.

    * documents keep their file sha as ``content_hash`` (it already is one) and their
      ``quality`` as ``confidence``;
    * chunks get ``sha256(normalized_text)`` and inherit their document's quality as a
      documented proxy for parse confidence (per-chunk quality was never measured in v1);
    * tables/figures get a content hash over caption+payload and a best-effort ``chunk_id``
      join to the first atomic chunk on the same page (evidence ids encode doc+page).
    Returns counts. Idempotent: rows that already carry a snapshot_id are skipped.
    """
    migrate(conn)
    stats = {"documents": 0, "chunks": 0, "tables": 0, "figures": 0, "chunk_links": 0}
    legacy = "run-legacy-baseline"
    conn.execute("INSERT OR IGNORE INTO ingest_runs VALUES (?,?,?,?,?,?,?,?)",
                 (legacy, datetime.now(timezone.utc).isoformat(), pipeline_version or "v1",
                  "unknown", "", "", "", "backfilled"))
    doc_quality: dict[str, float] = {}
    for doc_id, quality in conn.execute(
            "SELECT document_id, quality FROM documents WHERE snapshot_id IS NULL").fetchall():
        doc_quality[doc_id] = quality
    conn.execute("UPDATE documents SET snapshot_id=?, content_hash=sha256, "
                 "created_by='parser', confidence=quality WHERE snapshot_id IS NULL",
                 (legacy,))
    stats["documents"] = len(doc_quality)

    rows = conn.execute("SELECT chunk_id, document_id, normalized_text FROM chunks "
                        "WHERE snapshot_id IS NULL").fetchall()
    conn.executemany(
        "UPDATE chunks SET snapshot_id=?, content_hash=?, created_by='parser', "
        "confidence=? WHERE chunk_id=?",
        [(legacy, content_hash(t or ""), doc_quality.get(d), cid) for cid, d, t in rows])
    stats["chunks"] = len(rows)

    for table, extra in (("tables", "caption || rows_json"), ("figures", "caption || kind || number")):
        try:
            erows = conn.execute(
                f"SELECT evidence_id, document_id, {extra} FROM {table} "
                "WHERE snapshot_id IS NULL").fetchall()
        except Exception:
            continue
        for eid, doc_id, payload in erows:
            conn.execute(f"UPDATE {table} SET snapshot_id=?, content_hash=?, "
                         "created_by='parser' WHERE evidence_id=?",
                         (legacy, content_hash(payload or ""), eid))
            m = _EVIDENCE_RE.match(eid or "")
            if m:
                page_idx = int(m.group(3))
                hit = conn.execute("SELECT chunk_id FROM chunks WHERE document_id=? "
                                   "AND pdf_page_index=? AND chunk_kind='atomic' "
                                   "ORDER BY page_start LIMIT 1",
                                   (m.group(2), page_idx)).fetchone()
                if hit:
                    conn.execute(f"UPDATE {table} SET chunk_id=? WHERE evidence_id=?",
                                 (hit[0], eid))
                    stats["chunk_links"] += 1
        stats[table] = len(erows)
    conn.commit()
    return stats
