"""Human-approval proposal queue (stub).

AI-proposed trace links, curated facts or mutations are submitted here and remain
``pending`` until a human reviewer approves or rejects them. Approved proposals
may then be applied; rejected ones are retained for audit.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Literal

ProposalStatus = Literal["pending", "approved", "rejected"]


@dataclass
class Proposal:
    proposal_id: str
    kind: str
    payload: dict = field(default_factory=dict)
    status: ProposalStatus = "pending"
    created_by: str = "agent"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    reviewer: str = ""
    decision_reason: str = ""
    decided_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProposalQueue:
    def __init__(self) -> None:
        self._proposals: dict[str, Proposal] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def submit(self, kind: str, payload: dict | None = None, *,
              created_by: str = "agent", proposal_id: str | None = None) -> Proposal:
        pid = proposal_id or str(uuid.uuid4())
        prop = Proposal(proposal_id=pid, kind=kind,
                        payload=dict(payload or {}), created_by=created_by)
        with self._lock:
            self._proposals[pid] = prop
            self._order.append(pid)
        return prop

    def get(self, proposal_id: str) -> Proposal | None:
        with self._lock:
            return self._proposals.get(proposal_id)

    def list(self, status: ProposalStatus | None = None) -> list[Proposal]:
        with self._lock:
            out = [self._proposals[pid] for pid in self._order
                   if pid in self._proposals]
        if status is not None:
            out = [p for p in out if p.status == status]
        return list(out)

    def list_pending(self) -> list[Proposal]:
        return self.list("pending")

    def approve(self, proposal_id: str, reviewer: str = "human",
                reason: str = "") -> Proposal:
        with self._lock:
            prop = self._proposals.get(proposal_id)
            if prop is None:
                raise KeyError(f"unknown proposal: {proposal_id}")
            prop.status = "approved"
            prop.reviewer = reviewer
            prop.decision_reason = reason
            prop.decided_at = datetime.now(timezone.utc).isoformat()
            return prop

    def reject(self, proposal_id: str, reviewer: str = "human",
               reason: str = "") -> Proposal:
        with self._lock:
            prop = self._proposals.get(proposal_id)
            if prop is None:
                raise KeyError(f"unknown proposal: {proposal_id}")
            prop.status = "rejected"
            prop.reviewer = reviewer
            prop.decision_reason = reason
            prop.decided_at = datetime.now(timezone.utc).isoformat()
            return prop

    def clear(self) -> None:
        with self._lock:
            self._proposals.clear()
            self._order.clear()

    # Aliases.
    def pending(self) -> list[Proposal]:
        return self.list_pending()

    def all(self) -> list[Proposal]:
        return self.list()


# Process-wide default queue.
DEFAULT_QUEUE = ProposalQueue()


def get_default_queue() -> ProposalQueue:
    return DEFAULT_QUEUE
