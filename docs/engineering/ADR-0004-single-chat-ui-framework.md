# ADR-0004: Single Supported Chat UI Framework

- Status: Proposed
- Date: 2026-12-08
- Deciders: AsrBrain maintainers
- Related: `docs/implementation/PHASE0_AUDIT.md`, `docs/requirements/IMPROVEMENT_STUDY.md`, `apps/streamlit/app.py`, `frontend/`, `apps/api/main.py`

## Context

The repository currently exposes multiple chat surfaces:

- **FastAPI backend** (`apps/api/main.py`) provides the canonical chat/conversation/evidence API.
- **Streamlit UI** (`apps/streamlit/app.py`) is the functional product UI (chat, sources, trace, graph, evidence, upload, export/import, feedback).
- **React/Next UI** (`frontend/`) is a skeleton using the same API contract but lacks feature parity.

Maintaining two user-facing chat frameworks duplicates UX logic, testing, docs, and release effort, and conflicts with the plan goal of "all chat bot on one frame work".

## Decision

Adopt **one supported user-facing chat UI framework**:

1. **FastAPI** remains the only backend/chat API.
2. **Streamlit** is the single supported product chat UI until a parity migration is explicitly approved.
3. **React/Next (`frontend/`)** is marked **experimental/legacy (not supported for product use)**. It may be kept for future migration spikes but is not a release target and must not receive duplicate feature work.
4. New chat features land in FastAPI + Streamlit only.
5. A future migration to React/Next requires an approved parity plan, Playwright e2e coverage for core journeys, and removal/deprecation of the Streamlit entrypoint in the same release.

## Consequences

### Positive
- One chat UX to test, document, and support.
- Faster feature delivery and lower regression surface.
- Clear entrypoint for users (`make ui` / `streamlit run apps/streamlit/app.py`).

### Negative / risks
- Streamlit limits custom product UX compared with a dedicated React app.
- Future React migration will require deliberate parity work.

## Implementation notes

- Update README/Makefile/dev scripts/docker docs to point to one supported UI.
- Add a clear note in `frontend/README`/UI copy that it is experimental and not the supported chat path.
- Do not delete `frontend/` data/code without explicit approval; keep it isolated.
- Revisit when Phase 7 UI redesign is scheduled and a design-approved React parity plan exists.
