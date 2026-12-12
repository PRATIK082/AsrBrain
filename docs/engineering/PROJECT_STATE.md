# Project State — AsrBrain

**Date:** 2026-12-10  
**Branch:** `feature/token-optimization`  
**HEAD (local):** 138b1d4 `feat: token optimization (lean AGENTS.md, DCP config, MCP pruning, optimization guide)`

## Current verified state

- Python: 3.14.3 (local).
- Existing baseline (from recent work on this branch): Slices 1–5 implemented (auth/workspaces/collections, evidence/preview contract, model provider registry, pipeline config versioning, bounded reasoning/multi-hop/conflict detection), Mermaid rendering fixes, self-context/feature catalog, deployment profiles, OIDC provider integration, embedding benchmark runner, ASIL-aware filtering.
- Eval fixture baseline (Phase 1 measurement, synthetic fixture; no AUTOSAR PDF/LLM): 313 cases (255 train / 58 holdout), context_recall=0.5543, hit_rate=0.9273, latency_p95_s=0.015s, failures={gold_evidence_not_retrieved:14, no_evidence_retrieved:2, ok:297}. Gate: PASSED (`reports/evaluation/fixture/gate.json`).
- Real golden baseline (Phase 1 retrieval-only, `autosar_golden_v2.jsonl`, split=all, `--allow-drift` because frozen holdout hash drifted 1fb28fc265ef -> 8307bb9452f5 after golden changed; measurement only, no tuning): n=355, context_recall=0.1312 [0.1011,0.1613], context_precision=0.0213, requirement_recall=0.9737, hit_rate=0.2829, latency_p95_s=0.075s, failures={gold_evidence_not_retrieved:184, no_evidence_retrieved:1, ok:170}. Report: `reports/evaluation/phase1_v2/report.md`. Worst categories: multi_hop (0.0573), definition (0.1364), table_lookup (0.1364), configuration (0.2963), api_lookup (0.3667), requirement_lookup (0.3104); many categories 0.0 (adversarial/unanswerable/code_explanation/impact_analysis/release_comparison/runtime_behaviour/test_analysis/traceability). This is below MASTER_PROMPT targets and needs diagnosis before optimization.

## Active decisions

- ADR-0001: base branch/selective cherry-pick.
- ADR-0002: local embeddings/Qdrant (proposed).
- ADR-0003: auth password hashing.
- ADR-0004 (proposed): single supported chat UI framework = Streamlit; FastAPI is backend; React/Next frontend is experimental/legacy until approved parity migration.

## Known gaps / next actions (plan-aligned)

1. Phase 1: record full golden-set baseline (retrieval + full LLM mode as appropriate), per-category scores, 20 worst failures, expert-review CSV; wire CI eval gate.
2. Chat unification: keep one supported chat UI (Streamlit), migrate/remove duplicate frontend only after approved parity plan.
3. Phase 2-6: missing ingestion adapters (DBC/LDF/FIBEX/A2L/tree-sitter/ReqIF/test artifacts), graph ontology/templated queries, agent tools with human approval queue, release diff/supersession.
4. Phase 7: UI redesign + evidence drawer + Playwright e2e + WCAG AA audit.
5. Phase 8: hardening/release (RBAC hardening, observability, SAFETY_NOTE review, reproducible full stack, licence review).

## Validation evidence (this session)

- `python -m src.evaluation.fixture --out data/canonical/fixture.db` (pass)
- `python -m src.indexing.build --canonical data/canonical/fixture.db --out data/indexes/fixture` (pass)
- `python -m src.evaluation.build --canonical data/canonical/fixture.db --golden data/benchmarks/fixture_golden.jsonl --split data/benchmarks/fixture_holdout.json --review reports/evaluation/fixture_review.csv` (pass)
- `python -m src.evaluation.cli run --golden data/benchmarks/fixture_golden.jsonl --split data/benchmarks/fixture_holdout.json --canonical data/canonical/fixture.db --index data/indexes/fixture --out reports/evaluation/fixture --mode retrieval --label ci-fixture` (pass)
- `python -m src.evaluation.gate --run reports/evaluation/fixture/latest.json --gate data/benchmarks/eval_gate_ci.json --report reports/evaluation/fixture/gate.json` (GATE PASSED)

## Cleanup pass (2026-12-10, uncommitted working tree)

Reuse-first dead-code/logging/duplication cleanup across src + tests:

- Removed unused imports/variables in ~20 modules (ruff F401/F841 evidence), deleted a duplicated `_record_usage` definition in `src/generation/answer.py`, removed a dead no-op budget block in `src/tools/base.py`, simplified redundant status logic in `src/agent/tools.py`, and replaced the 7-branch YAML line parser in `src/config/settings.py` with `str.partition`.
- Consolidated the four duplicated `_env_bool` implementations (settings, system/context, ingestion/parsers, retrieval/flags) plus `_env_int`/`_env_float` into new stdlib-only `src/utils/env.py`; the module-level wrappers remain for call-site compatibility.
- Logging audit: no unneeded logging found (only the 2 legitimate stage-logger calls in `src/observability/logging.py`; `print()` only in CLI/`__main__` entry points and scripts). Nothing removed.
- Validation: `python -m pytest -q --no-header` => 209 passed, 1 skipped, 92 warnings in 199.08s (same as pre-change baseline); `python -m ruff check` clean on every touched file.
- Pending decision: backward-compat shim packages `src/agents/`, `src/tools/` re-export shims, `src/agent_tools.py`, `src/workflows/proposal_queue.py` are unreferenced in the repo but are deliberate compat surface - deletion awaits user approval.
