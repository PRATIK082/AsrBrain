# Implementation Plan: AsrBrain - Multi-Domain Engineering Brain

**Branch**: `001-ai-brain-platform` | **Date**: 2026-12-12 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-ai-brain-platform/spec.md`

## Summary

Evolve the existing AUTOSAR-focused RAG stack into a domain-agnostic engineering brain without
rewriting the proven core. The plan extends the current pipeline (ingestion adapters, canonical
store, hybrid retrieval, evidence-contract answering, evaluation harness, tools, security
workspaces, FastAPI + Streamlit UI) with: formal adapter registries, multi-language code
intelligence, read-only database connectors with validated NL-to-query, research-data
provenance, an approval-gated modification workflow, domain packs, workspace tenancy and
continuous evaluation. Delivery follows the nine phases already defined in the spec, each gated
by tests plus golden-set evaluation.

## Technical Context

**Language/Version**: Python 3.11+ (constitution); development machine runs 3.14.3

**Primary Dependencies**: Existing - FastAPI, uvicorn, pydantic v2, pydantic-settings,
streamlit, numpy, httpx, qdrant-client, argon2-cffi, pypdf; optional pymupdf/pillow/
sentence-transformers/torch. Planned, behind optional extras - tree-sitter grammars,
per-family database drivers, a SQL parser/validator (see research.md)

**Storage**: SQLite canonical store (`data/canonical/canonical.db`) today; Qdrant vector store
(`http://localhost:6333`, collection `autosar_chunks`); existing graph store; PostgreSQL +
pgvector is the constitution's target default. All access stays behind store interfaces.

**Testing**: pytest (unit / integration / retrieval suites, 209 passed + 1 skipped baseline),
ruff, golden-set evaluation harness in CI

**Target Platform**: Windows (development), Linux (deployment) via Docker
(`docker/Dockerfile.api`, `docker/Dockerfile.streamlit`, `docker/Dockerfile.frontend`);
on-prem and air-gapped capable

**Project Type**: Python web service + Streamlit UI + CLI (single project)

**Performance Goals**: p95 answer latency <= 8 s; 1M chunks per workspace without schema
changes; incremental re-indexing

**Constraints**: Offline-capable; evidence-only answers with citations; read-only database
access; no secrets in the repository; advisory, not authoritative, for safety decisions

**Scale/Scope**: Multi-workspace tenancy; mixed corpora (documents, code, research data,
live databases); 10k+ documents and repositories per workspace

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Gate question | Verdict |
|---|---|---|
| I. Evidence-Only Answers | Does every new answer path (DB, research, code) produce citations and the three outcomes? | PASS - new evidence kinds extend the existing `Evidence` contract; no path bypasses the answer engine |
| II. Domain-Agnostic Core | Are new capabilities added as adapters, not domain branches? | PASS - adapter registries and domain packs are the delivery mechanism |
| III. Provider-Agnostic, On-Prem | Does the plan require a cloud service? | PASS - local providers remain default; cloud is opt-in per workspace |
| IV. Measure Before Optimizing | Does each phase define measurable validation? | PASS - each phase adds golden cases and reports NFR-001 metrics |
| V. Gated Steps | Are migrations reversible and phases small? | PASS - phases are independently shippable; index changes get backup + reversible scripts |
| VI. Reuse Before Build | Is existing functionality reused? | PASS - store, retrieval, answer engine, tools, security and UI are extended, not replaced |
| VII. Human Authority | Can the agent write without approval? | PASS - proposals require approval, apply in a sandboxed worktree, and are auditable/rollback-able |
| VIII. Observable and Auditable | Are new actions traced? | PASS - existing stage tracing and tool budgets extend to connectors and proposals |

No violations. No entries in Complexity Tracking beyond the justified adapter indirection.

## Project Structure

### Documentation (this feature)

```text
specs/001-ai-brain-platform/
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/           # Phase 1 output
│   ├── README.md
│   ├── adapters.md
│   ├── api.md
│   └── proposal.md
└── tasks.md             # Phase 2 output (/speckit.tasks - not created here)
```

### Source Code (repository root)

```text
src/
├── ingestion/           # extend: source/parser adapter registry, archives, URL, git, OCR
│   ├── adapters.py      # NEW  SourceAdapter/ParserAdapter protocols + registry
│   ├── parsers.py       # extend: new format adapters
│   └── ...
├── code_intelligence/   # extend: tree-sitter registry, symbols, call graph, entry points
├── connectors/          # NEW  read-only DB connectors, schema introspection, NL->query
│   ├── base.py          #      Connector protocol, read-only guard, result citations
│   ├── sql.py           #      relational families
│   ├── graph.py         #      Neo4j/Memgraph/AGE
│   └── document.py      #      MongoDB, Elasticsearch, Redis
├── diff/                # extend: diff-to-symbol mapping, impact analysis
├── workflows/           # extend: proposal workflow, approval gates
├── plugins/             # extend: domain-pack manifest, loader, enable/disable
├── security/            # extend: workspace isolation, RBAC, retention, audit
├── retrieval/           # extend: workspace-scoped filters, new evidence kinds
├── generation/          # extend: evidence rendering for queries/research cells
├── evaluation/          # extend: golden cases per capability and domain
└── ...

apps/
├── api/                 # extend: sources, chat, db, proposals, workspaces endpoints
└── streamlit/           # extend: upload, workspace picker, proposal review UI

tests/
├── contract/            # NEW  adapter/connector/proposal contract tests
├── integration/         # extend: end-to-end per capability
├── unit/                # extend: per module
└── retrieval/           # extend: retrieval ablations
```

**Structure Decision**: Single Python project. Existing top-level packages are extended in
place (`ingestion`, `code_intelligence`, `diff`, `workflows`, `plugins`, `security`,
`retrieval`, `generation`, `evaluation`). One new package, `src/connectors/`, is justified
because database connectivity is shared by ingestion (schema import), retrieval (live query
evidence) and generation (query drafting), so it cannot live inside any single existing layer.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|--------------------------------------|
| Adapter registries for sources, parsers, connectors and domain packs | NFR-007 requires new formats/languages/databases without core edits; the matrix spans dozens of each | Hard-coded branches in the pipeline create O(formats) coupling and regress the core on every addition |
| One new `src/connectors/` package | DB connectivity is consumed by three layers and needs a single read-only enforcement point | Putting it under `ingestion/` or `retrieval/` would create a dependency cycle or duplicate the safety guard |

## Phase Plan (mapped to spec roadmap)

- **Phase 1 - Generalize acquisition and parsing** (spec Phase 1): adapters, archives, URL, git,
  OCR, format regression corpus.
- **Phase 2 - Multi-language code intelligence** (spec Phase 2): tree-sitter registry, call
  graph, entry points, diff mapping.
- **Phase 3 - Database connectors and DB chat** (spec Phase 3): connector protocol, read-only
  guard, schema introspection, NL->query validation, citations.
- **Phase 4 - Research data pipeline** (spec Phase 4): notebook/CSV/Parquet provenance, numeric
  guard, aggregate execution.
- **Phase 5 - Agentic modification** (spec Phase 5): proposal schema, sandboxed apply, approval
  and rollback.
- **Phase 6 - Domain packs** (spec Phase 6): manifest, loader, AUTOSAR pack extraction.
- **Phase 7 - Scale, tenancy, hardening** (spec Phase 7): workspace isolation, RBAC, retention,
  drift detection, deployment packaging.
- **Phase 8 - Continuous evaluation** (spec Phase 8): golden-set growth, CI gates, dashboards.

Each phase ships independently: plan -> approve -> implement -> test + eval -> summary -> STOP.

## Post-Design Constitution Re-Check

After Phase 1 design artifacts (data model, contracts, quickstart): all eight gates still PASS.
The design adds interfaces only; no principle is weakened. Open product questions (second
department, retention/compliance profile) remain owner decisions recorded in research.md.
