# Contracts: 001-ai-brain-platform

**Date**: 2026-12-12

Interface contracts for the platform. Three groups:

| File | Contract type | Consumers |
|---|---|---|
| [adapters.md](./adapters.md) | Python Protocols (source, parser, connector, domain pack, provider) | ingestion, connectors, plugins, generation |
| [api.md](./api.md) | REST/JSON endpoints | FastAPI service, Streamlit UI, CLI |
| [proposal.md](./proposal.md) | Proposal JSON schema + approval state machine | agent workflows, API, UI, audit |

Rules common to all contracts:

- Versioned: additive changes only within a minor version; breaking changes need an ADR.
- Every response that carries an answer includes `Evidence[]` and the outcome
  (`ANSWERED` | `PARTIAL` | `ABSTAIN`).
- No contract accepts raw credentials; secrets are references resolved server-side.
- Errors are `{ "error": { "code": str, "message": str, "retryable": bool } }`.
