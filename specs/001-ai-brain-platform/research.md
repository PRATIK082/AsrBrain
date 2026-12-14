# Research: AsrBrain - Multi-Domain Engineering Brain

**Feature**: 001-ai-brain-platform | **Date**: 2026-12-12

All Technical Context unknowns are resolved below unless explicitly marked OPEN (owner decision).
The spec's four `[NEEDS CLARIFICATION]` items are handled in the last section.

## R1. Code intelligence engine

- **Decision**: tree-sitter as the primary multi-language engine; LSP invoked only when a
  language server is installed and the user opts in for higher precision. Generic chunking and
  lexical retrieval remain the Tier 3 fallback.
- **Rationale**: tree-sitter provides fast, error-tolerant syntax trees for every Tier 1/2
  language with one uniform API, no per-language runtime, and deterministic output for tests.
  LSP adds precise references but requires per-language servers that are not always installed.
- **Alternatives considered**: LSP-only (heavy per-language setup, flaky in CI); regex/lexical
  only (no call graph, fails FR-010/FR-011); language-specific analyzers (O(languages) code).

## R2. Symbol and call-graph storage

- **Decision**: store symbols and relations in the existing knowledge graph as typed entities
  (`symbol`, `file`, `module`, `test`) and edges (`CALLS`, `IMPORTS`, `DEFINES`, `INHERITS`),
  with file/line anchors; the graph is rebuildable from the canonical store.
- **Rationale**: the repo already has a graph layer with ontology; reusing it keeps one source
  of truth and satisfies FR-005 (rebuildable) and FR-010 without a second index.
- **Alternatives considered**: dedicated code index (duplicate infrastructure); SQLite tables
  only (loses multi-hop queries used for impact analysis).

## R3. SQL validation for database chat

- **Decision**: `sqlglot` as the single SQL parser/validator dependency: parse, enforce a
  SELECT/EXPLAIN-only statement whitelist, reject multiple statements, inject/verify a row limit
  and dialect-specific timeouts. Non-SQL families use their own query validators (Cypher
  read-only clause check, MongoDB `find`/`aggregate` without `$out`/`$merge`).
- **Rationale**: hand-rolled regex validation is a known injection footgun; sqlglot covers all
  relational dialects in the matrix with one maintained dependency.
- **Alternatives considered**: `sqlparse` (no semantic AST, weak dialect support); driver-level
  read-only transactions only (defense in depth is still needed at the statement level).
- **Dependency assessment**: MIT license, active maintenance, pure Python, no transitive
  runtime services; justified by NFR-004 (fail closed).

## R4. Database driver strategy

- **Decision**: core defines a `Connector` protocol with no driver dependency; each family is an
  optional extra (`pip install asrbrain[postgres]`, `[mongo]`, `[neo4j]`, ...). `sqlite3` from
  the standard library is always available for tests and the quickstart.
- **Rationale**: avoids installing a dozen drivers for every deployment, keeps the on-prem
  image small, and matches the repo's existing optional-dependency pattern
  (pymupdf/pillow/sentence-transformers/torch).
- **Alternatives considered**: SQLAlchemy for all relational access (large dependency and
  still needs drivers); bundling every driver (supply-chain and image-size cost).

## R5. Workspace isolation in stores

- **Decision**: every canonical-store row carries `workspace_id`; vector points carry
  `workspace_id` in the payload and queries always filter on it (one collection per workspace
  only when a customer demands physical separation); graph nodes carry `workspace_id` as a
  property with mandatory predicates in every query.
- **Rationale**: logical isolation is testable, avoids O(workspaces) collections, and keeps
  cross-workspace leakage a single enforcement point per store (SC-007).
- **Alternatives considered**: database-per-workspace (operationally heavy at this scale);
  collection-per-workspace (multiples schema management); no isolation until Phase 7 (would
  force a migration later).

## R6. Proposal sandbox and rollback

- **Decision**: proposals apply to a dedicated git worktree on a throwaway branch; tests run
  there; the audit record stores base revision, diff hash and test evidence. Rollback = discard
  the worktree + branch; approved changes are merged only by a human.
- **Rationale**: worktrees are native git (no new dependency), preserve the user's working tree,
  and make rejection a no-op (FR-017, US5 acceptance 3).
- **Alternatives considered**: patch files only (no test execution); copy of the repo (slow,
  space-heavy); direct in-place edit (violates Principle VII).

## R7. Domain pack format

- **Decision**: a pack is a directory (optionally a wheel) with `pack.yaml` manifest
  (name, version, compatible core range, parser entry points, ontology files, terminology,
  templates, retention profile) plus Python entry points. The loader validates the manifest,
  registers parsers/ontology into the existing registries, and can be enabled/disabled per
  workspace without core edits.
- **Rationale**: follows the existing plugin directory (`src/plugins/`) and keeps packs
  installable/removable (SC-006).
- **Alternatives considered**: hard-coded pack list (violates NFR-007); separate service per
  pack (operational overhead).

## R8. Deployment target

- **Decision**: Docker Compose on a single on-prem server first (existing Dockerfiles for API,
  Streamlit and frontend); Kubernetes manifests deferred to a later phase. Air-gapped installs
  use an offline image bundle.
- **Rationale**: matches the existing docker assets and the advisory/on-prem product shape;
  K8s adds no user value until multi-team scale-out is real.
- **Alternatives considered**: Kubernetes-first (premature); bare-metal venv (harder to
  reproduce for customers).

## R9. Retention and compliance

- **Decision**: per-workspace retention policy with sane default "keep"; export and hard-delete
  APIs; a domain pack may require a compliance profile (for example ISO 26262 record retention)
  that blocks deletion of audit-relevant artifacts. GDPR-style delete is always available for
  non-regulated workspaces.
- **Rationale**: one mechanism covers both regulated and unregulated customers without core
  branches.
- **Alternatives considered**: global retention setting (too coarse); hard-coded automotive
  rules (violates Principle II).

## R10. Cloud LLM policy

- **Decision**: local providers remain the default; cloud providers are opt-in per workspace by
  an admin, with an explicit data-egress warning. No feature requires the cloud.
- **Rationale**: Principle III and NFR-005; the provider abstraction already exists.
- **Alternatives considered**: local-only (some customers want cloud speed); cloud-default
  (violates on-prem-first).

## R11. Research-data provenance

- **Decision**: represent notebook/CSV/Parquet rows and cells as canonical chunks with
  structural anchors (`file`, `sheet/table`, `row`, `column`, `cell range`), plus a hash of the
  source file. Numbers in answers must appear verbatim in a cited cell (extending the existing
  exact-token guard).
- **Rationale**: reuses the Evidence model and the guard; satisfies US4's "every number
  traceable".
- **Alternatives considered**: storing the dataframe separately (breaks unified retrieval);
  summarizing without anchors (unverifiable answers).

## R12. Python version and typing

- **Decision**: support Python 3.11+ (constitution); use `from __future__ import annotations`
  and Protocol classes for interfaces. CI tests on 3.11 and the current stable release.
- **Rationale**: matches the constitution and the existing code style; Protocols keep adapters
  duck-typed without inheritance.

## R13. Graph store choice

- **Decision**: keep the existing graph store behind its interface for now;
  Neo4j/Memgraph/AGE remains the constitution's deploy-time default. A store swap requires an
  ADR.
- **Rationale**: no evidence that the current store blocks the roadmap; changing it now would
  be an unmeasured architecture change.

## Open questions (owner decisions)

| Item | Status | Needed by |
|---|---|---|
| Second department after automotive engineering | OPEN | Phase 4 (domain pack priority) |
| Cloud LLM providers allowed? | Resolved as opt-in per workspace (R10) - confirm policy | Phase 1 |
| Deployment target | Resolved as Docker Compose on-prem (R8) - confirm | Phase 7 |
| Retention/compliance requirements | Resolved as per-workspace profiles (R9) - confirm regulated profile | Phase 7 |
| Real-time audio/video ingestion | OPEN (spec out-of-scope list) | later |

## Spec clarifications summary

- Second department: still OPEN - cannot be invented; needs the owner.
- Cloud LLM: default local, cloud opt-in (R10).
- Deployment: Docker Compose, on-prem/air-gapped (R8).
- Retention/compliance: configurable workspace profiles (R9).
