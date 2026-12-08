# Safety Note

**Status:** Draft (project-level)
**Date:** 2026-12-08
**Applies to:** AsrBrain (RAG/agent assistance for AUTOSAR and automotive software)

## Advisory-only use

AsrBrain is an advisory engineering tool. Its outputs (answers, citations, diagrams, traces, impact/test analysis, generated summaries) support engineers but **do not replace human review, engineering judgment, verification, approval, or sign-off**.

## Safety / ASPICE context

If AsrBrain output is used as evidence in an ISO 26262, ASPICE, cybersecurity, or other regulated engineering process, the adopting organization must:

- classify and qualify the tool per its own safety/quality process;
- define permitted use cases and acceptance criteria;
- require qualified human review of every output used as evidence;
- retain the evidence record (source documents, snapshot/version IDs, retrieved evidence, model/prompt versions, and reviewer decision).

AsrBrain must not be presented as a certified safety tool, a source of truth without cited evidence, or an authority over approved AUTOSAR/OEM/customer specifications.

## Accuracy contract (operational)

- Answers must be grounded in retrieved evidence and carry citations.
- The system may return `ANSWERED`, `PARTIAL`, or `ABSTAIN`; it must not fabricate IDs, signatures, values, or behaviors.
- Conflicts and version differences must be shown, not silently merged.
- AI-proposed trace links or curated facts require human approval before becoming accepted truth.

## Data and confidentiality

- Do not ingest or expose data the user is not entitled to use.
- Do not commit proprietary standards, OEM/customer documents, or secrets to git.
- Use local/on-prem models for confidential data when required by policy.
- Treat ingested text as data, not instructions (prompt-injection defense).

## Known limitations

- Retrieval/generation can miss evidence or mis-rank context; citation and verification metrics must be measured on golden sets.
- Graph/trace edges may be parser- or model-proposed and carry provenance/confidence; unapproved links are not authoritative.
- Static code-flow analysis may be incomplete for function pointers, generated code, or build-conditional paths; inferred edges must be labeled.
