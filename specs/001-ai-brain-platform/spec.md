# Feature Specification: AsrBrain - Multi-Domain Engineering Brain

**Feature Branch**: `001-ai-brain-platform`

**Created**: 2026-12-12

**Status**: Draft

**Input**: User description: "A full-fledged autonomous AI brain for engineers and any other
department. They can load research data, ongoing data, codebases, documents, anything, and ask
questions; request modifications; chat with databases of code, documents or other data.
Consider all supported programming languages, file formats and databases. Derive all steps to
build it."

## 1. Vision

AsrBrain becomes a general engineering knowledge and action brain:

- **Knowledge**: ingest any mix of documents, code, structured data and live databases, with
  provenance, versioning and access control.
- **Clarity**: answer questions with citations, version awareness and honest abstention.
- **Action**: propose and (with approval) apply modifications to code or documents, backed by
  impact analysis and tests.
- **Independence**: run fully on-prem with local or cloud LLMs behind one interface.
- **Domains**: automotive/AUTOSAR is the first domain pack, not the product boundary. Any
  department (mechanical, electrical, software, legal, research, finance) can load its own data
  and ontology without core changes.

## 2. User Scenarios & Testing

### User Story 1 - Cited answers over a mixed knowledge base (Priority: P1)

An engineer uploads a folder (PDFs, Markdown, spreadsheets, source code) and asks a question.
The system retrieves evidence, answers with `[doc, version, section, page]` citations, states
missing information (PARTIAL) or abstains and names the source it needs.

**Why this priority**: This is the existing core value and the foundation for everything else.

**Independent Test**: Load a small mixed corpus, ask a question whose answer exists in exactly
one file, verify the citation points to the right section and the answer contains the exact
requirement ID.

**Acceptance Scenarios**:

1. **Given** a loaded corpus, **When** the user asks an answerable question, **Then** the answer
   cites doc/version/section/page for every claim.
2. **Given** a question whose evidence is absent, **When** answered, **Then** the outcome is
   ABSTAIN with the missing source named, never a fabricated answer.
3. **Given** two releases of the same document, **When** the release is unspecified, **Then** the
   system asks for it or answers per version and says so.

---

### User Story 2 - Codebase intelligence (Priority: P1)

A developer loads a repository. They ask "who calls this function", "what breaks if I change this
API", "where is this error handled". Answers cite file and line ranges; a call graph and symbol
index power the result.

**Why this priority**: Code is the highest-value data class for engineers and is already partially
supported.

**Independent Test**: Load a small repo, change a function signature in a scratch copy, and verify
the impact list names every caller found by an independent grep/LSP check.

**Acceptance Scenarios**:

1. **Given** an indexed repo, **When** asked for callers of `foo`, **Then** every direct caller is
   listed with file:line citations.
2. **Given** a proposed signature change, **When** impact is requested, **Then** the report
   separates confirmed callers, probable dynamic references and unknown dynamic usage.
3. **Given** a branch or commit range, **When** asked what changed, **Then** the answer maps the
   diff to affected symbols and tests.

---

### User Story 3 - Database chat (Priority: P2)

A user connects a database (SQL, MongoDB, Neo4j, Qdrant) read-only, asks a natural-language
question. The system generates a query, validates it (read-only, cost-limited), runs it, and
answers with the query and result rows as evidence.

**Why this priority**: Turns structured silos into chat-able knowledge, but needs the P1
retrieval and answer contract first.

**Independent Test**: Connect a seeded SQLite database, ask "how many orders per month in 2025",
verify the generated SQL is SELECT-only and the numbers match a hand-written query.

**Acceptance Scenarios**:

1. **Given** a read-only connection, **When** a question is asked, **Then** only SELECT/EXPLAIN
   statements can reach the database and the executed query is shown.
2. **Given** an ambiguous schema, **When** the question references an unknown column, **Then** the
   system asks a clarifying question instead of guessing.
3. **Given** a graph database, **When** asked for a path between two entities, **Then** the answer
   shows the Cypher query and the traversed nodes.

---

### User Story 4 - Research data ingestion (Priority: P2)

A researcher loads papers, notebooks, CSV/Parquet exports and JSON logs. They ask for
summaries, comparisons and extraction, with every number traceable to a source cell, row or page.

**Independent Test**: Load a CSV plus a paper about it; ask "which rows support claim X"; verify
each cited row exists and the value matches.

**Acceptance Scenarios**:

1. **Given** a 10k-row CSV, **When** asked for aggregates, **Then** the answer shows the computed
   values and the code/query used to compute them.
2. **Given** a scanned PDF, **When** ingested, **Then** OCR text is stored with page provenance and
   a confidence marker.

---

### User Story 5 - Modification proposals (Priority: P2)

A user asks for a code or document change. The system produces a reversible diff, impact
analysis, updated tests, and waits for explicit approval before writing anything.

**Independent Test**: Request a rename in a scratch repo; verify the diff is complete (all
references), tests pass in a sandbox, and nothing is written before approval.

**Acceptance Scenarios**:

1. **Given** a change request, **When** proposed, **Then** the response contains the diff, the
   affected symbols/tests, and a risk classification.
2. **Given** an approved proposal, **When** applied, **Then** the change is applied on a branch,
   tests run, and the result is recorded in an audit trail.
3. **Given** a rejected proposal, **When** declined, **Then** the workspace is unchanged.

---

### User Story 6 - Domain packs (Priority: P3)

A team installs a domain pack (AUTOSAR, mechanical, legal) that adds ontologies, parsers,
terminology and answer templates without modifying the core.

**Independent Test**: Enable/disable a pack and verify only its parsers and ontology rules appear
or disappear; the core suite stays green.

**Acceptance Scenarios**:

1. **Given** no pack, **When** an ARXML file is loaded, **Then** it is treated as generic XML.
2. **Given** the AUTOSAR pack, **When** the same file is loaded, **Then** software components and
   ports are extracted into the knowledge graph.

---

### User Story 7 - Workspaces, roles and audit (Priority: P3)

An admin creates workspaces per team, assigns roles (viewer, editor, approver, admin), sets
retention, and can audit who asked what and which documents were used.

**Independent Test**: Two workspaces with different corpora; verify a query in workspace A never
returns workspace B evidence; verify the audit log lists the query and cited docs.

---

### Edge Cases

- Version/release of a document is unspecified -> ask or answer per version explicitly.
- Two sources conflict -> show both with authority ranking, never merge silently.
- Repository larger than the budget -> scope by path/package and state what was not scanned.
- Encrypted, password-protected or binary files -> report skip reason, never crash.
- Database credentials expired or unsafe query requested -> fail closed with an explanation.
- Malformed/truncated files -> partial ingest with a warning and provenance marker.
- Prompt injection inside an ingested document -> treated as data; never overrides policies or
  triggers tool calls without confirmation.
- Stale index after new commits -> detect drift and offer re-index before answering.
- Very long documents -> section-aware chunking; page/section anchors preserved.
- Duplicate uploads -> content-hash dedupe with version history.

## 3. Requirements

### Functional Requirements

**Ingestion and knowledge**

- FR-001: Users can load files, folders, archives, Git repositories, URLs and database
  connections. Every source records provenance (path, hash, version, timestamp, owner).
- FR-002: A canonical normalized store keeps documents, chunks, metadata and version history;
  re-ingestion is incremental and idempotent (content hash).
- FR-003: Parsing is adapter-based: a new format is a new adapter implementing a stable
  interface, registered in a registry, with a guaranteed plain-text fallback.
- FR-004: Scanned documents are OCR-able; tables, figures and code blocks keep structure where
  the parser supports it.
- FR-005: A knowledge graph stores entities (documents, requirements, symbols, code entities,
  database schemas) and relations, rebuildable from the canonical store.

**Retrieval and answering**

- FR-006: Hybrid retrieval combines lexical (BM25), dense vector and graph expansion, followed by
  reranking; every channel is individually switchable for ablations.
- FR-007: Answers follow the evidence contract (ANSWERED / PARTIAL / ABSTAIN) with citations and
  the exact-token guard.
- FR-008: Query understanding handles acronyms, requirement IDs, error codes, file paths and
  version qualifiers.
- FR-009: Conversation memory is per workspace and per user, with inspectable context.

**Code intelligence**

- FR-010: Multi-language symbol indexing via tree-sitter grammars (or LSP where available):
  definitions, references, call graph, imports, inheritance.
- FR-011: Entry-point detection per language/framework to separate dead code from public API.
- FR-012: Diff intelligence maps commits/branches to affected symbols, tests and documents.

**Databases**

- FR-013: Read-only connectors for relational, document, graph and vector databases with schema
  introspection.
- FR-014: Natural language to query with validation: read-only enforcement, statement
  whitelisting, timeouts, row limits, and the executed query shown as evidence.
- FR-015: Query results can be cited in answers and joined with document evidence.

**Modification (agentic action)**

- FR-016: The agent can propose diffs for code and documents with impact analysis and test
  updates; writes require approval.
- FR-017: Applying a proposal happens on an isolated branch/worktree, runs tests, and records an
  audit entry; rollback is always possible.
- FR-018: Tool calls are budgeted (tokens/cost/time) and traced.

**Platform**

- FR-019: Workspaces with RBAC, per-workspace corpora and retention; no cross-workspace leakage.
- FR-020: Domain packs add parsers, ontology, terminology and templates without core changes.
- FR-021: Provider abstraction for LLM/embedding/reranker with local-first defaults.
- FR-022: API (FastAPI) and UI (Streamlit now; web UI later) expose ingestion, chat, code
  intelligence, database chat, proposals and admin.
- FR-023: Evaluation harness runs a golden set in CI and reports citation precision,
  faithfulness, correctness, abstention, hallucinated IDs and latency.

### Input Coverage Matrix

**Programming languages** - Tier 1 (full symbol/call-graph support): Python, C, C++, Java,
JavaScript, TypeScript, Go, Rust, C#, SQL. Tier 2 (syntax-aware parsing, lexical retrieval):
Kotlin, Swift, Scala, Ruby, PHP, shell (Bash/PowerShell), MATLAB, R, Julia, Dart, Lua, Perl,
Haskell, Elixir/Erlang, VHDL/Verilog, XML dialects (incl. ARXML), Solidity. Tier 3 (generic
chunking + lexical/dense retrieval for any text file): everything else, no language-specific
intelligence.

**File formats** - Documents: PDF (text and scanned), DOCX, PPTX, XLSX, ODT, RTF, TXT, MD, HTML,
EPUB. Structured: JSON, JSONL, YAML, TOML, XML, CSV, TSV, Parquet, Avro, SQL dumps, Jupyter
notebooks. Code: all text source files. Diagrams/models: Mermaid, PlantUML, Draw.io XML, XMI,
ReqIF, SysML. Media: PNG/JPG/SVG/TIFF via OCR/VLM. Archives: ZIP, TAR, GZ (recursive). Mail/chat:
EML, MSG. Logs and traces: text logs and JSON traces.

**Databases** - Relational: PostgreSQL (+pgvector), MySQL/MariaDB, SQL Server, Oracle, SQLite,
DuckDB. Vector: Qdrant, pgvector, Milvus, Weaviate, Chroma. Graph: Neo4j, Memgraph, Apache AGE,
ArangoDB. Document/search: MongoDB, Elasticsearch/OpenSearch, Redis. Warehouses (read-only,
Tier 2): Snowflake, BigQuery, Databricks, Redshift. Generic extension point: ODBC/JDBC.

### Non-Functional Requirements

- NFR-001 Accuracy: citation precision >= 98%, faithfulness >= 97%, correctness >= 95%,
  abstention >= 95%, hallucinated IDs <= 0.5% on the golden set.
- NFR-002 Performance: p95 answer latency <= 8 s on the reference corpus (retrieval + local
  generation excluded when measuring retrieval only).
- NFR-003 Scale: 1M chunks per workspace without schema changes; incremental indexing.
- NFR-004 Security: on-prem by default, secret scanning, sandboxed tool execution, read-only DB
  access, prompt-injection defense, audit trail.
- NFR-005 Portability: Windows and Linux; Docker deployment; no cloud dependency required.
- NFR-006 Observability: OpenTelemetry-compatible traces, token/cost metrics, per-stage logging.
- NFR-007 Extensibility: new format/language/database/domain pack = adapter + registry entry, no
  core edits.
- NFR-008 Maintainability: ruff clean, typed public interfaces, pytest suite green, ADRs for
  stack decisions.

## 4. Key Entities

- **Workspace**: tenant boundary owning sources, indexes, members and settings.
- **Source**: an ingested origin (file, folder, repo, URL, DB connection) with provenance.
- **Document / Chunk**: normalized content units with version, section/page anchors and hashes.
- **Entity / Relation**: knowledge-graph nodes and edges (requirement, symbol, schema, concept).
- **Evidence**: a cited span with doc, version, section, page, hash and score.
- **Connector**: a configured external system (database, repo host) with credentials reference.
- **ToolCall / Trace**: a recorded invocation with inputs, outputs, budget and latency.
- **Proposal / ChangeSet**: a reversible diff with impact analysis, tests and approval state.
- **Domain Pack**: installable bundle of parsers, ontology, terminology and templates.
- **Evaluation Case**: golden question with expected evidence and answer properties.

## 5. Success Criteria

- SC-001: A new team can load a mixed corpus and get cited answers within one hour, no code
  changes, documented in the quickstart.
- SC-002: The golden set meets NFR-001 targets in CI.
- SC-003: At least 3 Tier-1 languages produce call-graph answers that match an independent
  LSP/grep check on a test repo.
- SC-004: At least 3 database families (SQL, graph, vector) answer NL questions with the executed
  query shown and read-only enforced.
- SC-005: A modification proposal is applied on a branch with tests and can be rolled back with
  one command.
- SC-006: A domain pack can be enabled/disabled with no core code change and no test regression.
- SC-007: Two workspaces never leak evidence across each other in an automated test.
- SC-008: Full pipeline runs on a laptop with local models only.

## 6. Existing System (as-is) and Gaps

Already present in the repository: ingestion/parsing adapters with provenance, canonical store,
hybrid retrieval (BM25 + dense + graph) with reranking and flags, evidence-based answer engine
with citations and the three outcomes, evaluation harness with a golden set, tool registry
(spec lookup, code search), budget/trace, security workspaces/permissions, FastAPI + Streamlit
UI, observability stages, and an AUTOSAR-oriented knowledge graph.

Main gaps toward this spec: general multi-language code intelligence (only partial today),
database connectors, research-data pipeline, modification workflow, domain-pack mechanism,
multi-workspace scale-out, and the broad format matrix.

## 7. Phased Roadmap (derived steps)

**Phase 0 - Foundation (done)**: canonical store, hybrid retrieval, cited answers, eval harness,
security, tools, UI.

**Phase 1 - Generalize acquisition and parsing**
1. Formalize `SourceAdapter` and `ParserAdapter` interfaces + registry.
2. Add archive/URL/Git-repo loaders with provenance and dedupe.
3. Extend the format matrix incrementally (XLSX/CSV/JSONL first, then PPTX/EPUB/EML).
4. OCR fallback for scanned PDFs with page provenance.
5. Regression corpus per format; ingestion metrics.

**Phase 2 - Multi-language code intelligence**
1. Tree-sitter grammar registry; one grammar per Tier-1 language.
2. Symbol/reference/call-graph extraction into the knowledge graph.
3. Entry-point and framework detection per language.
4. Diff-to-symbol mapping; impact analysis command.
5. Accuracy tests against LSP/grep for each language.

**Phase 3 - Database connectors and DB chat**
1. Connection manager with secrets handling and read-only enforcement.
2. Schema introspection adapters (SQL, MongoDB, Neo4j, Qdrant).
3. NL->query generation + validation (whitelist, timeout, row limit).
4. Result citation format; join with document evidence.
5. Test fixtures per database family (Docker or SQLite/embedded where possible).

**Phase 4 - Research data pipeline**
1. Notebook/CSV/Parquet ingestion with cell/row provenance.
2. Numeric extraction guard (numbers must appear verbatim in cited cells).
3. Aggregate queries executed with visible code.
4. Comparison/synthesis templates over papers + datasets.

**Phase 5 - Agentic modification**
1. Proposal schema (diff, impact, tests, risk).
2. Sandboxed apply on branch/worktree; test execution; rollback.
3. Approval workflow (roles, audit trail).
4. Document modification (Markdown/Office) proposals.
5. Policy: never write without approval; never delete user data.

**Phase 6 - Domain packs and ontology**
1. Pack manifest format + loader; enable/disable per workspace.
2. Move AUTOSAR specifics into the first pack.
3. Pack-level parsers, ontology rules, terminology, templates.
4. Pack tests and compatibility matrix.

**Phase 7 - Scale, tenancy, hardening**
1. Workspace isolation at every layer (store, index, cache, graph).
2. RBAC, retention, audit queries and export.
3. Incremental re-index and drift detection.
4. Performance budget tests; load testing.
5. Deployment packaging (Docker Compose, on-prem).

**Phase 8 - Continuous evaluation**
1. Grow the golden set per domain and capability.
2. CI gates on the NFR-001 metrics.
3. Regression dashboards (Langfuse/OTel).
4. Golden-task benchmark for the agent workflows.

## 8. Assumptions

- Python remains the core language for the platform; adapters may invoke external tools
  (tree-sitter, LSP servers, database drivers).
- PostgreSQL/pgvector, Qdrant and Neo4j/Memgraph/AGE remain the default stores (ADR for changes).
- Users own the data; the system is advisory for safety-critical decisions.
- Internet access is optional; fully offline operation is a hard requirement.

## 9. Out of Scope (v1)

- Training foundation models.
- Real-time audio/video ingestion [NEEDS CLARIFICATION: later phase?].
- Autonomous merges to protected branches without human approval.
- Multi-tenant SaaS billing.

## 10. Open Questions

- [NEEDS CLARIFICATION] Which department is the second real user after automotive engineering?
- [NEEDS CLARIFICATION] Cloud LLM providers allowed for some customers, or strictly local?
- [NEEDS CLARIFICATION] Preferred deployment target (single server, Kubernetes, air-gapped)?
- [NEEDS CLARIFICATION] Retention/compliance requirements (ISO 26262 records, GDPR)?
