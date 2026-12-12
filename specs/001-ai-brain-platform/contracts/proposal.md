# Proposal Contract

A Proposal is the only path through which the agent may change code or documents (constitution
Principle VII). It is created as a draft, reviewed, approved by a human, applied in a sandbox,
and can be rolled back.

## JSON schema

```json
{
  "id": "prop_01J...",
  "workspace_id": "ws_...",
  "kind": "code_change | document_change",
  "target": {"path": "src/foo.py", "base_revision": "git:abc123 | sha256:..."},
  "request": "human-readable change request",
  "diff": "unified diff text",
  "impact": {
    "confirmed": [{"file": "src/a.py", "line": 10, "symbol": "foo"}],
    "probable": [{"file": "src/b.py", "line": 3, "reason": "dynamic import"}],
    "unknown": ["plugin loading via entry points"],
    "tests": ["tests/unit/test_foo.py::test_bar"]
  },
  "tests": {"commands": ["pytest -q tests/unit/test_foo.py"], "results": [{"cmd": "...", "exit_code": 0}], "sandbox": "worktree:/tmp/..."},
  "risk": "low | medium | high",
  "status": "draft | pending_approval | approved | rejected | applied | failed | rolled_back",
  "approver": null,
  "applied_branch": null,
  "audit_id": "aud_...",
  "created_at": "2026-12-12T00:00:00Z"
}
```

## State machine

```text
draft -> pending_approval -> approved -> applied -> rolled_back
                          \-> rejected
approved -> failed            (tests fail during apply)
```

Rules:

- `draft` is editable by the requester; after `pending_approval` the diff is immutable.
- `approve` requires role `approver` or `admin`; self-approval by the requesting agent is
  impossible (the agent is not a member with a role).
- `apply` runs in a dedicated git worktree on a throwaway branch; the main working tree is never
  touched.
- `reject` is a no-op on the workspace (US5 acceptance 3).
- `rollback` discards the worktree/branch and records the reversal in the audit trail.
- Every transition appends an AuditEvent `{actor, action, object_ref, ts}`.
- No proposal may delete user data; deletions require a separate explicit owner action.

## Validation rules

- `diff` must apply cleanly to `base_revision` in the sandbox.
- `impact.unknown` must be non-empty when dynamic references are detected - never silently
  claim completeness.
- `tests.results` must include at least one executed command for `code_change` before
  `pending_approval`.
- `risk` is derived: high when public API/schema changed or impact unknown; medium when a
  symbol has external callers; low otherwise.
