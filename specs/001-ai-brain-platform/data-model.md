# Data Model: AsrBrain - Multi-Domain Engineering Brain

**Feature**: 001-ai-brain-platform | **Date**: 2026-12-12 | **Spec**: [spec.md](./spec.md)

Every persisted row carries `workspace_id` (except global evaluation cases and domain-pack
catalog entries). Timestamps are UTC ISO-8601. IDs are opaque strings (ULID/UUID).

## Workspace and access

### Workspace
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| name | str | unique per deployment |
| created_at | datetime | |
| retention_days | int | 0 = keep forever (default) |
| compliance_profile | str | `none` (default) or a domain-pack profile, e.g. `iso26262` |
| settings | json | provider choice, feature flags |

Relationships: has many Members, Sources, Connectors, Proposals, AuditEvents.
Validation: name non-empty; retention_days >= 0; compliance profile must be provided by an
enabled domain pack.

### Member
| Field | Type | Notes |
|---|---|---|
| workspace_id | str (FK) | |
| user_id | str | |
| role | enum | `viewer`, `editor`, `approver`, `admin` |

Validation: one role per (workspace, user); at least one admin per workspace.
State: role changes are audited.

## Knowledge ingestion

### Source
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| kind | enum | `file`, `folder`, `archive`, `git`, `url`, `database` |
| uri | str | path/URL/DSN reference (credentials are references, never stored) |
| content_hash | str | sha256 of the source snapshot |
| version | str | document release or git revision |
| owner | str | uploading user |
| ingested_at | datetime | |
| status | enum | `pending`, `ingesting`, `ready`, `partial`, `failed`, `skipped` |

Validation: re-ingestion with the same `content_hash` is a no-op (idempotent, FR-002);
`failed`/`skipped` always carry a reason. State transitions: pending -> ingesting -> ready |
partial | failed; any state -> ingesting on explicit re-index.

### Document
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| source_id | str (FK) | |
| workspace_id | str (FK) | |
| title | str | |
| version | str | release/baseline if detected |
| mime | str | |
| content_hash | str | |
| metadata | json | parser, page count, language, confidence |

Relationships: many Chunks; many Entities via anchors.

### Chunk
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| document_id | str (FK) | |
| workspace_id | str (FK) | |
| ordinal | int | order in document |
| text | str | normalized content |
| section_path | list[str] | heading hierarchy |
| page | int \| null | PDF page |
| structural_anchor | json | `{sheet,row,column,cell_range}` for research data, `{file,line_start,line_end}` for code |
| content_hash | str | dedupe |
| embedding_ref | str \| null | vector-store point id |

Validation: text non-empty; exactly one of page / structural_anchor may be null; ordinal unique
per document.

## Knowledge graph

### Entity
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| kind | enum | `document`, `requirement`, `symbol`, `module`, `test`, `db_schema`, `concept` |
| name | str | canonical name |
| properties | json | language, file path, requirement ID, ... |

### Relation
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| src_id | str (FK Entity) | |
| dst_id | str (FK Entity) | |
| kind | enum | `DEFINES`, `CALLS`, `IMPORTS`, `INHERITS`, `REFERENCES`, `SATISFIES`, `RELATES_TO` |
| properties | json | line, confidence, evidence chunk id |

Validation: both endpoints in the same workspace; every relation cites at least one chunk.

## Evidence and retrieval

### Evidence
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| kind | enum | `document`, `code`, `database_row`, `research_cell` |
| document_id / chunk_id | str \| null | for text evidence |
| query_text | str \| null | executed SQL/Cypher for database evidence |
| result_ref | json \| null | row ids / cell anchors |
| version | str | |
| section | str | |
| page | int \| null | |
| content_hash | str | |
| score | float | fused retrieval score |

Validation: every claim in an answer maps to >= 1 Evidence; database evidence always includes
the executed query; research evidence always includes the cell anchor.

### Connector
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| family | enum | `postgres`, `mysql`, `sqlserver`, `oracle`, `sqlite`, `duckdb`, `qdrant`, `milvus`, `weaviate`, `chroma`, `neo4j`, `memgraph`, `age`, `arangodb`, `mongodb`, `elasticsearch`, `opensearch`, `redis`, `snowflake`, `bigquery`, `databricks`, `redshift`, `odbc` |
| dsn_ref | str | secret-manager key, never the credential itself |
| read_only | bool | must be true (enforced) |
| schema_cache | json | introspected tables/collections/labels |
| introspected_at | datetime | |

Validation: read_only cannot be false; connection test required before use; stale schema ->
re-introspect before answering.

## Agentic action

### Proposal
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| kind | enum | `code_change`, `document_change` |
| base_revision | str | git commit or document hash |
| diff | text | unified diff (reversible) |
| impact | json | affected symbols/files/tests, confirmed/probable/unknown |
| tests | json | commands + results in the sandbox |
| risk | enum | `low`, `medium`, `high` |
| status | enum | `draft`, `pending_approval`, `approved`, `rejected`, `applied`, `failed`, `rolled_back` |
| approver | str \| null | |
| applied_branch | str \| null | |
| audit_id | str | |

State transitions: draft -> pending_approval -> approved | rejected; approved -> applied |
failed; applied -> rolled_back. Only an `approver`/`admin` may approve; rejection leaves the
workspace unchanged.

### ToolCall / Trace
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| tool | str | registered tool name |
| args_hash | str | never raw secrets |
| result_summary | str | |
| budget | json | tokens/cost/time consumed |
| latency_ms | int | |
| trace_id | str | OpenTelemetry-compatible |

## Platform

### DomainPack
| Field | Type | Notes |
|---|---|---|
| name | str (PK part) | |
| version | str (PK part) | semver |
| manifest | json | parsers, ontology, templates, retention profile |
| enabled | bool | per workspace (join table WorkspacePack) |
| compatible_core | str | version range |

### EvaluationCase
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| question | str | |
| expected_evidence | json | doc/section/page or query result |
| checks | json | exact tokens, answer outcome, citation precision |
| domain | str | `automotive`, `software`, `research`, ... |
| capability | str | `rag`, `code`, `database`, `research`, `proposal` |

### AuditEvent
| Field | Type | Notes |
|---|---|---|
| id | str (PK) | |
| workspace_id | str (FK) | |
| actor | str | user or agent |
| action | str | `query`, `ingest`, `approve`, `apply`, `rollback`, `delete`, ... |
| object_ref | str | affected entity |
| ts | datetime | |

## Indexes

- canonical: `(workspace_id, content_hash)` unique per Source; `(document_id, ordinal)` unique
  per Chunk.
- vector: payload `workspace_id` indexed; filter mandatory.
- graph: `(workspace_id, kind, name)` on Entity; `(workspace_id, src_id, kind)` on Relation.
- audit: `(workspace_id, ts)`.

## Migration rules

All schema changes ship with a reversible migration script and a backup step (constitution
Principle V). No destructive migration runs without explicit owner approval.
