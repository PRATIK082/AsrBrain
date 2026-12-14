# API Contract (REST/JSON)

Base path `/api/v1`. All endpoints require a session or bearer token and are workspace-scoped
(`X-Workspace-Id` header or path). Errors follow the common envelope in README.md.

## Workspaces and members

| Method | Path | Purpose |
|---|---|---|
| POST | `/workspaces` | create `{name, retention_days?, compliance_profile?}` |
| GET | `/workspaces` | list visible workspaces |
| GET | `/workspaces/{id}` | detail + settings |
| PATCH | `/workspaces/{id}` | update settings (admin) |
| POST | `/workspaces/{id}/members` | `{user_id, role}` (admin) |
| DELETE | `/workspaces/{id}/members/{user_id}` | remove member (admin) |
| POST | `/workspaces/{id}/export` | async export job |
| DELETE | `/workspaces/{id}/data` | retention delete (admin + confirmation token) |

## Sources and ingestion

| Method | Path | Purpose |
|---|---|---|
| POST | `/sources` | `{kind, uri, options?}` -> Source job |
| GET | `/sources` | list with status filters |
| GET | `/sources/{id}` | detail, provenance, counts |
| POST | `/sources/{id}/reindex` | incremental re-index |
| DELETE | `/sources/{id}` | remove source + derived data (admin, audited) |
| GET | `/sources/{id}/documents` | documents and metadata |

Ingestion is asynchronous: the response returns `{source_id, status: "pending"}`; progress is
polled or streamed via `GET /sources/{id}/events` (SSE).

## Chat and retrieval

| Method | Path | Purpose |
|---|---|---|
| POST | `/chat` | `{query, conversation_id?, mode?}` -> answer |
| GET | `/chat/{conversation_id}` | history, inspectable context (FR-009) |
| POST | `/search` | retrieval only, no generation: `{query, top_k, channels?}` |

Answer response shape:

```json
{
  "outcome": "ANSWERED | PARTIAL | ABSTAIN",
  "answer": "markdown with [doc, version, section, page] citations",
  "confidence": 0.0,
  "evidence": [{"kind": "document", "document_id": "...", "version": "...",
                "section": "...", "page": 0, "score": 0.0}],
  "missing": ["source needed for ABSTAIN/PARTIAL"],
  "trace_id": "..."
}
```

## Code intelligence

| Method | Path | Purpose |
|---|---|---|
| POST | `/code/index` | `{repo_uri, languages?}` |
| GET | `/code/symbols?name=` | symbol lookup with file:line |
| GET | `/code/callers?symbol=` | inbound call graph |
| GET | `/code/callees?symbol=` | outbound call graph |
| POST | `/code/impact` | `{symbol, change_kind}` -> confirmed/probable/unknown |
| GET | `/code/diff?from=&to=` | diff-to-symbol mapping |

## Databases

| Method | Path | Purpose |
|---|---|---|
| POST | `/connectors` | `{family, dsn_ref, name}` (admin) |
| GET | `/connectors` | list with introspection status |
| POST | `/connectors/{id}/introspect` | refresh schema cache |
| POST | `/db/query` | `{connector_id, question}` -> generated + executed query |
| GET | `/db/query/{id}` | executed query, result rows, evidence |

`/db/query` response always includes `executed_query`, `rows_truncated`, and `evidence[]`.

## Proposals

| Method | Path | Purpose |
|---|---|---|
| POST | `/proposals` | `{kind, target, request}` -> draft proposal |
| GET | `/proposals` | filter by status |
| GET | `/proposals/{id}` | diff, impact, tests, risk |
| POST | `/proposals/{id}/approve` | approver/admin only |
| POST | `/proposals/{id}/reject` | leaves workspace unchanged |
| POST | `/proposals/{id}/apply` | sandboxed apply + tests |
| POST | `/proposals/{id}/rollback` | revert applied proposal |

See [proposal.md](./proposal.md) for the payload schema and state machine.

## Admin and audit

| Method | Path | Purpose |
|---|---|---|
| GET | `/admin/audit` | filter by workspace, actor, action, date |
| GET | `/admin/packs` | installed domain packs |
| POST | `/admin/packs/{name}/enable` | enable pack for workspace |
| POST | `/admin/packs/{name}/disable` | disable pack |
| GET | `/admin/eval` | latest golden-set metrics |
| GET | `/health` | liveness/readiness |
