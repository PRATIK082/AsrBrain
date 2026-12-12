# Quickstart Validation Guide

**Feature**: 001-ai-brain-platform | **Date**: 2026-12-12

Runnable validation scenarios that prove each capability end-to-end. Commands are given where
they exist today; scenarios that depend on planned implementation are expressed as the contract
behavior and the integration test that must exist before the phase is declared done.

## Prerequisites

- Python 3.11+ (`python --version`)
- `pip install -r requirements.txt`
- Optional per phase: `pymupdf`, `sentence-transformers`, `torch`; Qdrant at
  `http://localhost:6333` (or the configured fallback); domain-pack extras as introduced
- Windows: run commands directly - there is no `make`.

## Baseline (must stay green before and after every phase)

```powershell
python -m pytest -q --no-header
python -m ruff check src tests
```

Expected: 209 passed, 1 skipped (baseline) and `All checks passed`. New phases only add tests;
they never reduce this number.

## Scenario A - Mixed corpus cited answer (US1)

1. Create a workspace and load a folder containing one PDF, one Markdown file and one source
   file (`POST /sources` with `kind: "folder"`).
2. Ask a question whose answer is in exactly one file (`POST /chat`).
3. Validate:
   - `outcome` is `ANSWERED` and every sentence carries `[doc, version, section, page]`.
   - The exact requirement ID from the source appears verbatim in the answer.
   - Ask an unanswerable question -> `outcome` is `ABSTAIN` with the missing source named.
4. Integration test: `tests/integration/test_cited_answer.py`.

## Scenario B - Codebase intelligence (US2)

1. Index a small repository (`POST /code/index`).
2. `GET /code/callers?symbol=foo` -> every direct caller with `file:line`.
3. Compare with an independent `rg "foo\("` on the same repo; the confirmed list must match.
4. `POST /code/impact` for a signature change -> `confirmed`, `probable`, `unknown` are
   separated; `unknown` is non-empty when the repo uses dynamic imports.
5. Integration test: `tests/integration/test_code_intelligence.py`.

## Scenario C - Database chat (US3)

1. Seed a SQLite database and register it (`POST /connectors`, `family: "sqlite"`).
2. Ask "how many orders per month in 2025" (`POST /db/query`).
3. Validate:
   - The executed query is shown and is SELECT-only.
   - Numbers match a hand-written SQL query.
   - A request that would need `DELETE`/`UPDATE` is rejected by validation.
   - An ambiguous column produces a clarifying question, not a guess.
4. Integration test: `tests/integration/test_database_chat.py`.

## Scenario D - Research data (US4)

1. Load a CSV and a paper about it.
2. Ask "which rows support claim X".
3. Validate: every cited row exists and its value matches the answer; the answer shows the
   code/query used for aggregates.
4. Integration test: `tests/integration/test_research_pipeline.py`.

## Scenario E - Modification proposal (US5)

1. In a scratch repository, request a rename (`POST /proposals`).
2. Validate before approval:
   - The diff covers all references; tests were executed in the sandbox; risk is classified.
   - Nothing in the scratch repo changed.
3. `POST /proposals/{id}/approve` then `apply` -> branch created, tests run, audit entry
   recorded. `rollback` -> workspace restored.
4. Integration test: `tests/integration/test_proposal_workflow.py`.

## Scenario F - Domain pack (US6)

1. Without a pack, load an ARXML file -> treated as generic XML.
2. Enable the AUTOSAR pack (`POST /admin/packs/autosar/enable`), reload -> software components
   and ports appear in the graph.
3. Disable the pack -> the core test suite is still green and no pack state remains.
4. Integration test: `tests/integration/test_domain_packs.py`.

## Scenario G - Workspace isolation (US7)

1. Create workspaces A and B with different corpora.
2. Query A with a question whose answer exists only in B.
3. Validate: `outcome` is `ABSTAIN`; no B evidence appears; the audit log lists the query.
4. Integration test: `tests/integration/test_workspace_isolation.py`.

## Golden-set evaluation gate

Before a phase is declared done, run the evaluation harness on the golden set and record:
citation precision, faithfulness, correctness, abstention, hallucinated IDs and p95 latency.
Targets: >= 98%, >= 97%, >= 95%, >= 95%, <= 0.5%, <= 8 s (NFR-001/NFR-002). Results go into the
phase summary and `docs/engineering/PROJECT_STATE.md`.

## Expected outcomes summary

| Scenario | Contract evidence |
|---|---|
| A | [api.md](./contracts/api.md) chat response, [data-model.md](./data-model.md) Evidence |
| B | [adapters.md](./contracts/adapters.md) code intelligence, graph Entity/Relation |
| C | [adapters.md](./contracts/adapters.md) Connector read-only rules |
| D | [data-model.md](./data-model.md) research anchors, exact-token guard |
| E | [proposal.md](./contracts/proposal.md) state machine |
| F | [adapters.md](./contracts/adapters.md) DomainPack register/unregister |
| G | [data-model.md](./data-model.md) workspace_id on every row |
