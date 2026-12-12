# Tasks: AI Brain Platform (multi-domain engineering brain)

**Input**: Design documents from `/specs/001-ai-brain-platform/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: Required by the constitution (Principle IV, measure before optimizing) and by the repo's pytest/ruff rules; each user story gets contract and integration tests before its implementation tasks.

**Organization**: Tasks are grouped by user story (US1-US7) so each story can be implemented and validated independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., US1, US2)
- Every task names an exact file path under `src/`, `tests/`, `apps/` or `specs/`

## Path Conventions

- Single project at repository root: `src/`, `tests/`, `apps/api`, `apps/streamlit`
- New package `src/connectors/` (the only new package, justified in plan.md)
- Platform models live in `src/schema/platform.py`; canonical schema migrations in `src/ingestion/migrations.py`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Dependencies and package skeleton

- [ ] T001 Add `sqlglot` and `tree-sitter` (+ grammar wheels per Tier 1 languages) to `requirements.txt`
- [ ] T002 [P] Document optional database driver extras in `requirements.txt` comments (drivers are per-family extras, `sqlite3` always available)
- [ ] T003 [P] Create `src/connectors/__init__.py` exporting the connector registry
- [ ] T004 [P] Add platform settings (default workspace, retention default, cloud opt-in default) in `src/config/settings.py` (constraints: data-model.md Workspace.retention_days, Workspace.settings)
- [ ] T005 [P] Register pytest markers for `contract`, `integration` and `slow` in `tests/conftest.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Schema, workspace isolation, connectors and audit - required by every story

**WARNING**: No user story can start until this phase is complete

- [ ] T006 [P] Create platform models for Workspace and Member in `src/schema/platform.py` (constraints: data-model.md Workspace.name, Workspace.retention_days, Workspace.compliance_profile, Member.role)
- [ ] T007 [P] Create Source, Document and Chunk models in `src/schema/platform.py` (constraints: data-model.md Source.kind, Source.uri, Source.content_hash, Source.status, Document.mime, Chunk.ordinal, Chunk.section_path, Chunk.page, Chunk.structural_anchor, Chunk.embedding_ref)
- [ ] T008 [P] Create Entity and Relation models in `src/schema/platform.py` (constraints: data-model.md Entity.kind, Entity.name, Relation.kind)
- [ ] T009 [P] Create the Evidence model in `src/schema/platform.py` (constraints: data-model.md Evidence.kind, Evidence.query_text, Evidence.result_ref, Evidence.version, Evidence.section, Evidence.page, Evidence.score)
- [ ] T010 [P] Create the Connector model in `src/schema/platform.py` (constraints: data-model.md Connector.family, Connector.dsn_ref, Connector.read_only, Connector.schema_cache)
- [ ] T011 [P] Create Proposal and ToolCall models in `src/schema/platform.py` (constraints: data-model.md Proposal.kind, Proposal.base_revision, Proposal.diff, Proposal.impact, Proposal.tests, Proposal.risk, Proposal.status, Proposal.approver, Proposal.applied_branch, Proposal.audit_id, ToolCall.args_hash, ToolCall.budget, ToolCall.trace_id)
- [ ] T012 [P] Create DomainPack, EvaluationCase and AuditEvent models in `src/schema/platform.py` (constraints: data-model.md DomainPack.version, DomainPack.manifest, DomainPack.enabled, DomainPack.compatible_core, EvaluationCase.checks, EvaluationCase.capability, AuditEvent.action, AuditEvent.object_ref, AuditEvent.ts)
- [ ] T013 Add reversible platform-table migrations and indexes in `src/ingestion/migrations.py` (indexes: workspace_id, (workspace_id, content_hash), (document_id, ordinal), (workspace_id, ts))
- [ ] T014 [P] Propagate `workspace_id` through request/tool context in `src/system/context.py`
- [ ] T015 [P] Add a mandatory vector payload workspace filter helper in `src/retrieval/vector_store.py`
- [ ] T016 [P] Add graph workspace predicates to entity/relation queries in `src/graph/build.py`
- [ ] T017 Implement the Connector protocol with enforced `read_only` in `src/connectors/base.py` per contracts/adapters.md
- [ ] T018 [P] Implement the connector registry in `src/connectors/registry.py`
- [ ] T019 [P] Implement the audit-event writer in `src/security/audit.py`
- [ ] T020 [P] Extend role checks (`viewer`, `editor`, `approver`, `admin`) in `src/security/permissions.py` (constraints: data-model.md Member.role)
- [ ] T021 Add the workspace + role dependency to the API layer in `apps/api/deps.py`

**Checkpoint**: Foundation ready - user stories can start.

---

## Phase 3: User Story 1 - Cited answers over a mixed knowledge base (Priority: P1) MVP

**Goal**: Ingest mixed documents in a workspace and answer questions with per-claim citations or ABSTAIN.

**Independent Test**: quickstart scenario A - upload 2 documents, ask 3 questions, every claim carries `[doc, version, section, page]`, an unknown topic returns ABSTAIN.

### Tests for User Story 1

- [ ] T022 [P] [US1] Contract test for the chat endpoint in `tests/contract/test_chat_api.py`
- [ ] T023 [P] [US1] Integration test for scenario A in `tests/integration/test_platform_chat.py`

### Implementation for User Story 1

- [ ] T024 [P] [US1] Extend file/folder ingestion to carry `workspace_id` in `src/ingestion/project_sources.py`
- [ ] T025 [P] [US1] Persist documents and chunks with heading/page metadata in `src/ingestion/pipeline.py`
- [ ] T026 [US1] Scope hybrid retrieval (BM25 + dense + graph) to the workspace in `src/retrieval/pipeline.py`
- [ ] T027 [US1] Enforce evidence-only answers with ANSWERED/PARTIAL/ABSTAIN in `src/generation/answer.py`
- [ ] T028 [US1] Enforce the exact-token guard for IDs, numbers and units in `src/schema/evidence.py`
- [ ] T029 [US1] Implement `POST /api/v1/workspaces/{workspace_id}/chat` in `apps/api/routes/chat.py` per contracts/api.md
- [ ] T030 [US1] Add the workspace chat page in `apps/streamlit/app.py`
- [ ] T031 [US1] Record `query` audit events in `src/security/audit.py` (constraints: data-model.md AuditEvent.action)
- [ ] T032 [US1] Add US1 golden cases to `tests/fixtures/golden_platform.json`

**Checkpoint**: US1 is the MVP - validate scenario A before continuing.

---

## Phase 4: User Story 2 - Codebase intelligence (Priority: P1)

**Goal**: Parse a repository, build symbols/relations, and answer code questions with file:line evidence.

**Independent Test**: quickstart scenario B - ingest a sample repo, ask "who calls X", answer lists exact callers with file:line.

### Tests for User Story 2

- [ ] T033 [P] [US2] Contract test for the code endpoints in `tests/contract/test_code_api.py`
- [ ] T034 [P] [US2] Integration test for scenario B in `tests/integration/test_platform_code.py`

### Implementation for User Story 2

- [ ] T035 [P] [US2] Add the tree-sitter parser registry (Tier 1 languages) in `src/code_intelligence/parsers.py`
- [ ] T036 [P] [US2] Extract symbols and relations into Entity/Relation in `src/code_intelligence/symbols.py` (constraints: data-model.md Entity.kind, Relation.kind)
- [ ] T037 [US2] Ingest git repositories as Sources in `src/ingestion/project_sources.py` (constraints: data-model.md Source.kind, Source.version)
- [ ] T038 [US2] Scope the `code_search` tool to the workspace in `src/agent/tools.py`
- [ ] T039 [US2] Expose `GET /api/v1/workspaces/{workspace_id}/code/search` in `apps/api/routes/code.py`
- [ ] T040 [US2] Add the code explorer page in `apps/streamlit/app.py`
- [ ] T041 [US2] Add US2 golden cases to `tests/fixtures/golden_platform.json`

---

## Phase 5: User Story 3 - Database chat (Priority: P2)

**Goal**: Introspect a connected database and answer questions by running validated read-only queries.

**Independent Test**: quickstart scenario C - connect SQLite, ask "how many rows in table X", receive the number plus the executed SQL as evidence; a DROP statement is rejected.

### Tests for User Story 3

- [ ] T042 [P] [US3] Contract test for the database endpoints in `tests/contract/test_database_api.py`
- [ ] T043 [P] [US3] Integration test for scenario C in `tests/integration/test_platform_database.py`

### Implementation for User Story 3

- [ ] T044 [P] [US3] Implement the SQLite connector in `src/connectors/sqlite.py`
- [ ] T045 [P] [US3] Implement the PostgreSQL connector in `src/connectors/postgres.py`
- [ ] T046 [US3] Validate SQL with sqlglot (single statement, read-only whitelist, row limit) in `src/connectors/sql.py`
- [ ] T047 [US3] Cache introspected schema on the Connector in `src/connectors/registry.py` (constraints: data-model.md Connector.schema_cache)
- [ ] T048 [US3] Build database evidence with the executed query text in `src/retrieval/evidence.py` (constraints: data-model.md Evidence.kind, Evidence.query_text, Evidence.result_ref)
- [ ] T049 [US3] Expose `POST /api/v1/workspaces/{workspace_id}/databases/{connector_id}/query` in `apps/api/routes/databases.py`
- [ ] T050 [US3] Add US3 golden cases to `tests/fixtures/golden_platform.json`

---

## Phase 6: User Story 4 - Research data ingestion (Priority: P2)

**Goal**: Ingest CSV/XLSX/JSON/JSONL/Parquet research data with cell-level provenance.

**Independent Test**: quickstart scenario D - upload a spreadsheet, ask about a cell, the answer cites sheet/row/column.

### Tests for User Story 4

- [ ] T051 [P] [US4] Contract test for the sources upload endpoint in `tests/contract/test_sources_api.py`
- [ ] T052 [P] [US4] Integration test for scenario D in `tests/integration/test_platform_research.py`

### Implementation for User Story 4

- [ ] T053 [P] [US4] Add CSV/JSONL/Parquet parser adapters in `src/ingestion/parsers.py` (constraints: data-model.md Document.mime)
- [ ] T054 [P] [US4] Add XLSX sheet/cell parsing in `src/ingestion/parsers.py`
- [ ] T055 [US4] Persist `{sheet,row,column,cell_range}` anchors in `src/ingestion/pipeline.py` (constraints: data-model.md Chunk.structural_anchor)
- [ ] T056 [US4] Render research-cell citations in `src/generation/answer.py` (constraints: data-model.md Evidence.kind)
- [ ] T057 [US4] Expose `POST /api/v1/workspaces/{workspace_id}/sources` in `apps/api/routes/sources.py` per contracts/api.md

---

## Phase 7: User Story 5 - Modification proposals (Priority: P2)

**Goal**: Propose code/document changes with impact and tests, applied only after human approval, and rollback.

**Independent Test**: quickstart scenario E - ask for a code change, receive a diff + impact + test results, approve it, verify the change, roll back.

### Tests for User Story 5

- [ ] T058 [P] [US5] Contract test for the proposal endpoints in `tests/contract/test_proposal_api.py`
- [ ] T059 [P] [US5] Integration test for scenario E in `tests/integration/test_platform_proposal.py`

### Implementation for User Story 5

- [ ] T060 [P] [US5] Generate proposals from agent diffs in `src/workflows/proposals.py` (constraints: data-model.md Proposal.diff, Proposal.base_revision)
- [ ] T061 [P] [US5] Compute impact (confirmed/probable/unknown) in `src/diff/impact.py` (constraints: data-model.md Proposal.impact)
- [ ] T062 [US5] Run tests inside a sandbox worktree and record results in `src/workflows/proposals.py` (constraints: data-model.md Proposal.tests)
- [ ] T063 [US5] Implement the approval state machine in `src/workflows/proposals.py` (constraints: data-model.md Proposal.status, Proposal.approver, Proposal.risk)
- [ ] T064 [US5] Apply and roll back approved proposals in `src/workflows/proposals.py` (constraints: data-model.md Proposal.applied_branch, Proposal.audit_id)
- [ ] T065 [US5] Expose proposal endpoints in `apps/api/routes/proposals.py` per contracts/proposal.md
- [ ] T066 [US5] Add the proposal review page in `apps/streamlit/app.py`

---

## Phase 8: User Story 6 - Domain packs (Priority: P3)

**Goal**: Load/unload a domain pack per workspace without core changes.

**Independent Test**: quickstart scenario F - enable the automotive pack, a requirement-ID question resolves; disable it, the same question no longer uses the pack.

### Implementation for User Story 6

- [ ] T067 [P] [US6] Define the `pack.yaml` manifest schema in `src/plugins/domain_pack.py` (constraints: data-model.md DomainPack.manifest, DomainPack.compatible_core)
- [ ] T068 [P] [US6] Implement register/unregister symmetry in `src/plugins/domain_pack.py` per contracts/adapters.md
- [ ] T069 [US6] Persist per-workspace enable/disable in `src/plugins/registry.py` (constraints: data-model.md DomainPack.enabled)
- [ ] T070 [US6] Integration test for scenario F in `tests/integration/test_platform_domain_pack.py`

---

## Phase 9: User Story 7 - Workspaces, roles and audit (Priority: P3)

**Goal**: Multi-workspace administration with roles, audit trail and retention.

**Independent Test**: quickstart scenario G - create workspace, add viewer, viewer cannot approve, admin sees audit entries, retention job removes expired data.

### Implementation for User Story 7

- [ ] T071 [P] [US7] Implement workspace CRUD in `apps/api/routes/workspaces.py` (constraints: data-model.md Workspace.name)
- [ ] T072 [P] [US7] Implement member management in `apps/api/routes/workspaces.py` (constraints: data-model.md Member.role)
- [ ] T073 [US7] Implement the audit listing endpoint in `apps/api/routes/admin.py` (constraints: data-model.md AuditEvent.ts)
- [ ] T074 [US7] Implement the retention job in `src/security/retention.py` (constraints: data-model.md Workspace.retention_days, Workspace.compliance_profile)
- [ ] T075 [US7] Integration test for scenario G in `tests/integration/test_platform_admin.py`

---

## Phase 10: Polish & Cross-Cutting Concerns

- [ ] T076 [P] Update `docs/ARCHITECTURE_AS_IS.md` and `docs/MASTER_PROMPT.md` with the platform architecture
- [ ] T077 [P] Measure p95 latency for chat/code/database paths against NFR-001 (<= 8s) in `reports/platform_perf.md`
- [ ] T078 [P] Expand `tests/fixtures/golden_platform.json` to cover every capability (constraints: data-model.md EvaluationCase.capability, EvaluationCase.checks)
- [ ] T079 Security review of connectors, proposal sandbox and secret references in `docs/engineering/security/PLATFORM_REVIEW.md`
- [ ] T080 [P] Add connector rate/timeout limits in `src/connectors/base.py`
- [ ] T081 Run `python -m ruff check src tests` and fix all findings
- [ ] T082 Run `python -m pytest -q --no-header` and confirm no regression against the 209-passed baseline
- [ ] T083 Run the full `specs/001-ai-brain-platform/quickstart.md` scenario suite
- [ ] T084 Update `docs/engineering/PROJECT_STATE.md` and the Phase 0-8 roadmap status in `specs/001-ai-brain-platform/spec.md`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies
- **Foundational (Phase 2)**: depends on Setup - BLOCKS all stories
- **User Stories (Phases 3-9)**: depend on Foundational; US1 and US2 can run in parallel, US3-US7 may integrate with US1
- **Polish (Phase 10)**: depends on all desired stories

### User Story Dependencies

- **US1 (P1)**: MVP, no story dependencies
- **US2 (P1)**: independent of US1 (shares only Foundational)
- **US3 (P2)**: independent; reuses Evidence from US1
- **US4 (P2)**: independent; reuses ingestion from US1
- **US5 (P2)**: reuses US1 evidence and US2 code intelligence for impact analysis
- **US6 (P3)**: independent; can be enabled per workspace
- **US7 (P3)**: independent; audit hooks exist from Foundational

### Parallel Opportunities

- All `[P]` Setup tasks together
- All `[P]` Foundational model tasks (T006-T012) together
- After Foundational: US1, US2, US3, US4 can proceed in parallel by different developers
- Tests marked `[P]` within a story run together before implementation

---

## Parallel Example: User Story 1

```bash
# Tests first (must fail):
Task: "Contract test for the chat endpoint in tests/contract/test_chat_api.py"
Task: "Integration test for scenario A in tests/integration/test_platform_chat.py"

# Then parallel implementation:
Task: "Extend file/folder ingestion in src/ingestion/project_sources.py"
Task: "Persist documents and chunks in src/ingestion/pipeline.py"
```

---

## Implementation Strategy

### MVP First (User Story 1)

1. Phase 1 Setup
2. Phase 2 Foundational (blocks everything)
3. Phase 3 US1
4. STOP and validate scenario A
5. Demo/PR

### Incremental Delivery

1. Setup + Foundational -> foundation ready
2. US1 -> validate -> deliver (MVP)
3. US2 -> validate -> deliver
4. US3, US4 -> validate -> deliver
5. US5 -> validate (approval-gated) -> deliver
6. US6, US7 -> validate -> deliver
7. Polish

### Parallel Team Strategy

After Foundational: Developer A on US1, Developer B on US2, Developer C on US3/US4; US5 after US1+US2; US6/US7 last.

---

## Notes

- `[P]` tasks touch different files with no incomplete dependencies
- `[USx]` labels map tasks to spec.md user stories
- Every constrained field cites `data-model.md` at its canonical `Entity.field`
- Commit after each logical group; do not merge without owner approval
