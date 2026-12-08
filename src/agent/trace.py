"""Tool trace: an ordered record of every tool invocation in an agent run.

The trace is the audit trail required by the accuracy contract -- it records what
was called, with which arguments, what it returned and how long it took.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolTraceEntry:
    index: int
    tool: str
    args: dict = field(default_factory=dict)
    ok: bool = True
    duration_ms: int = 0
    error: str = ""
    summary: str = ""
    started_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "tool": self.tool,
            "args": self.args,
            "ok": self.ok,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "summary": self.summary,
        }


class ToolTrace:
    def __init__(self) -> None:
        self.entries: list[ToolTraceEntry] = []
        self._counter = 0

    def record(self, tool: str, args: dict | None = None, *, ok: bool = True,
               duration_ms: int = 0, error: str = "", summary: str = "",
               result: Any = None) -> ToolTraceEntry:
        self._counter += 1
        entry = ToolTraceEntry(index=self._counter, tool=tool,
                               args=dict(args or {}), ok=ok,
                               duration_ms=duration_ms, error=error, summary=summary)
        self.entries.append(entry)
        return entry

    def steps(self) -> int:
        return len(self.entries)

    def last(self) -> ToolTraceEntry | None:
        return self.entries[-1] if self.entries else None

    def to_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.entries]

    def to_dict(self) -> dict[str, Any]:
        return {"steps": self.steps(), "entries": self.to_list()}

    # Common alias.
    def entries_list(self) -> list[dict[str, Any]]:
        return self.to_list()


# Back-compat alias.
ToolTraceRecord = ToolTrace
