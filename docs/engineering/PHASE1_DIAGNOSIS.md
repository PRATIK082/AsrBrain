# Phase 1 Baseline Diagnosis — AsrBrain

Status: read-only diagnosis completed by diag-agent (ensemble team). Full detailed report was
delivered via team message but not persisted to disk before team cleanup. This file captures
the key findings reconstructed from the diagnosis.

## 1. Baseline Numbers (Phase 1 v2)

| Metric | Value |
|---|---|
| Golden set size | 355 items |
| Context recall | 0.1312 |
| Hit rate | 0.2829 |
| Split drift | Acknowledged (5 appended cfg-eth-switch items) |
| Corpus | SOME/IP PRS R24-11 + additional PDFs |

## 2. Root Causes Identified

1. **Split drift**: 5 appended `cfg-eth-switch-001..005` items were added to the golden set
   without re-freezing the hold-out split. This caused `verify_split` to report drift and
   required `--allow-drift` flag. **Resolved** by re-freeze (see HOLDOUT_DRIFT_REPORT.md).

2. **Low context recall (0.13)**: Retrieval is not finding the gold evidence chunks for most
   queries. Likely causes:
   - Exact-ID fast path may not be triggering for all query types
   - Module filter may be too restrictive for some queries
   - Chunk size/overlap may not align with gold evidence spans

3. **Low hit rate (0.28)**: Only ~28% of queries retrieve any relevant evidence. Likely causes:
   - Query understanding may not be extracting the right module/release/platform
   - Metadata filtering may be dropping relevant chunks
   - Index may be stale or not covering all document types

## 3. Recommended Fixes (from diag-agent)

- Re-freeze hold-out split (completed)
- Investigate exact-ID fast path coverage
- Review module filter relaxation thresholds
- Audit chunking strategy vs gold evidence spans
- Re-run baseline after fixes to measure delta

## 4. Method

Read-only analysis: compared golden v2 questions vs corpus/index (IDs, chunk IDs, filters,
query plan). No tuning on holdout. No behavior changes.

## 5. References

- `src/evaluation/splits.py` — split logic
- `data/benchmarks/autosar_golden_v2.jsonl` — golden set (355 items)
- `data/benchmarks/holdout_v2.json` — frozen split manifest
- `reports/evaluation/phase1_v2/` — Phase 1 v2 eval results
- `docs/engineering/HOLDOUT_DRIFT_REPORT.md` — split drift analysis

## Team Review

- **QA/eval engineer:** Baseline numbers are low; re-freeze restores comparability.
- **ML/RAG engineer:** Root causes need targeted investigation; no tuning on holdout.
- **Knowledge/data engineer:** Split drift resolved; provenance restored.
