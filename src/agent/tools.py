"""Agent tools: ``spec_lookup`` and ``code_search``.

Both tools are bounded: they charge one step (and a small cost) against the run
budget before executing and record an entry in the tool trace. Retrieved text is
treated as data, never as instructions.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any

from .budget import Budget
from .trace import ToolTrace


# Cost units (advisory) per tool invocation.
SPEC_LOOKUP_COST = 1.0
CODE_SEARCH_COST = 0.5


def _budget(budget: Budget | None) -> Budget:
    return budget if budget is not None else Budget()


def _trace(trace: ToolTrace | None) -> ToolTrace | None:
    return trace


def _record_trace(trace: ToolTrace | None, tool: str, args: dict, *, ok: bool,
                  duration_ms: int, error: str = "", summary: str = "") -> None:
    if trace is not None:
        trace.record(tool, args, ok=ok, duration_ms=duration_ms, error=error,
                     summary=summary)


def spec_lookup(query: str = "", *, pipeline: Any = None, chunks: list[dict] | None = None,
                top_k: int = 5, budget: Budget | None = None, trace: ToolTrace | None = None,
                **kwargs: Any) -> dict:
    """Look up specification evidence for a query / requirement id / API name.

    Returns a dict with ``status`` (``ANSWERED``/``PARTIAL``/``ABSTAIN``),
    ``evidence`` (list of chunk dicts) and ``budget`` snapshot.
    """
    b = _budget(budget)
    t0 = time.perf_counter()
    args = {"query": query, "top_k": top_k}
    tool_name = "spec_lookup"

    if not b.can_afford(steps=1, cost=SPEC_LOOKUP_COST):
        dur = int((time.perf_counter() - t0) * 1000)
        _record_trace(trace, tool_name, args, ok=False, duration_ms=dur,
                      error="budget exhausted")
        return {"tool": tool_name, "status": "ABSTAIN", "error": "budget exhausted",
                "evidence": [], "budget": b.snapshot()}

    b.charge(steps=1, cost=SPEC_LOOKUP_COST)

    try:
        evidence: list[dict] = []
        if pipeline is not None and hasattr(pipeline, "retrieve"):
            res = pipeline.retrieve(query, top_k_final=top_k)
            evidence = list(res.get("evidence") or [])
        elif chunks:
            q = (query or "").lower()
            for c in chunks:
                text = str(c.get("normalized_text") or c.get("text") or "")
                ids = [str(x).lower() for x in (c.get("requirement_ids") or [])]
                apis = [str(x).lower() for x in (c.get("api_names") or [])]
                if (q and (q in text.lower() or q in ids or q in apis)):
                    evidence.append(c)
            evidence = evidence[:top_k]
        else:
            # No index supplied: abstain honestly.
            dur = int((time.perf_counter() - t0) * 1000)
            _record_trace(trace, tool_name, args, ok=True, duration_ms=dur,
                          summary="no index supplied")
            return {"tool": tool_name, "status": "ABSTAIN",
                    "reason": "no retrieval pipeline or chunks supplied",
                    "evidence": [], "budget": b.snapshot()}

        if not evidence:
            status = "ABSTAIN"
        elif len(evidence) < max(1, top_k // 2):
            status = "PARTIAL"
        else:
            status = "ANSWERED"

        summary = f"retrieved {len(evidence)} evidence chunk(s)"
        dur = int((time.perf_counter() - t0) * 1000)
        _record_trace(trace, tool_name, args, ok=True, duration_ms=dur,
                      summary=summary)
        return {"tool": tool_name, "status": status, "query": query,
                "evidence": evidence, "count": len(evidence),
                "budget": b.snapshot()}
    except Exception as exc:  # never kill the agent loop
        dur = int((time.perf_counter() - t0) * 1000)
        _record_trace(trace, tool_name, args, ok=False, duration_ms=dur,
                      error=f"{type(exc).__name__}: {exc}")
        return {"tool": tool_name, "status": "ABSTAIN", "error": str(exc),
                "evidence": [], "budget": b.snapshot()}


def code_search(query: str = "", *, source: str = "", path: str = "",
               sources: list[Any] | None = None, paths: list[str] | None = None,
               store: Any = None, top_k: int = 20, case_sensitive: bool = False,
               budget: Budget | None = None, trace: ToolTrace | None = None,
               **kwargs: Any) -> dict:
    """Search code (C/C++/Python/...) for a symbol, API or text pattern.

    Accepts inline ``source``, a single ``path``, lists of ``sources``/``paths``,
    or a knowledge-graph ``store``. Returns matches with file + line + snippet.
    """
    b = _budget(budget)
    t0 = time.perf_counter()
    tool_name = "code_search"
    args = {"query": query, "top_k": top_k}

    if not b.can_afford(steps=1, cost=CODE_SEARCH_COST):
        dur = int((time.perf_counter() - t0) * 1000)
        _record_trace(trace, tool_name, args, ok=False, duration_ms=dur,
                      error="budget exhausted")
        return {"tool": tool_name, "status": "ABSTAIN", "error": "budget exhausted",
                "matches": [], "budget": b.snapshot()}

    b.charge(steps=1, cost=CODE_SEARCH_COST)

    try:
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(query, flags) if query else None
        except re.error:
            pattern = None
            needle = (query or "").lower()

        def _match_line(line: str) -> bool:
            if pattern is not None:
                return bool(pattern.search(line))
            if query:
                return (query in line) if case_sensitive else (needle in line.lower())
            return False

        # Collect (file_path, content) pairs.
        pairs: list[tuple[str, str]] = []
        if source:
            pairs.append((path or "<input>", source))
        if path and os.path.isfile(path) and not source:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    pairs.append((path, f.read()))
            except OSError:
                pass
        for s in (sources or []):
            if isinstance(s, dict):
                pairs.append((s.get("path", "<input>"), s.get("content", "") or s.get("source", "")))
            elif isinstance(s, (tuple, list)) and len(s) >= 2:
                pairs.append((str(s[0]), str(s[1])))
            elif isinstance(s, str):
                pairs.append(("<input>", s))
        for p in (paths or []):
            if os.path.isfile(p):
                try:
                    with open(p, encoding="utf-8", errors="replace") as f:
                        pairs.append((p, f.read()))
                except OSError:
                    continue
            elif os.path.isdir(p):
                for root, _, files in os.walk(p):
                    for fn in files:
                        if fn.endswith((".c", ".h", ".cpp", ".hpp", ".py", ".arxml", ".txt", ".md")):
                            fp = os.path.join(root, fn)
                            try:
                                with open(fp, encoding="utf-8", errors="replace") as f:
                                    pairs.append((fp, f.read()))
                            except OSError:
                                continue

        if store is not None:
            # Knowledge-graph fallback: search function/api nodes.
            try:
                nodes = []
                if hasattr(store, "find_nodes"):
                    nodes = store.find_nodes(label_contains=query, limit=top_k) if query else store.find_nodes(limit=top_k)
                for n in nodes:
                    pairs.append((f"graph:{n.get('label', '')}",
                                  str((n.get("properties") or {}).get("source", ""))))
            except Exception:
                pass

        matches: list[dict] = []
        for fpath, content in pairs:
            for i, line in enumerate(content.splitlines(), start=1):
                if _match_line(line):
                    matches.append({
                        "file": fpath,
                        "line": i,
                        "snippet": line.strip(),
                    })
                    if len(matches) >= top_k:
                        break
            if len(matches) >= top_k:
                break

        status = "ANSWERED" if matches else "ABSTAIN" if not pairs else "PARTIAL"
        if not pairs:
            status = "ABSTAIN"
        summary = f"found {len(matches)} match(es) in {len(pairs)} source(s)"
        dur = int((time.perf_counter() - t0) * 1000)
        _record_trace(trace, tool_name, args, ok=True, duration_ms=dur,
                      summary=summary)
        return {"tool": tool_name, "status": status, "query": query,
                "matches": matches, "count": len(matches),
                "sources_searched": len(pairs), "budget": b.snapshot()}
    except Exception as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        _record_trace(trace, tool_name, args, ok=False, duration_ms=dur,
                      error=f"{type(exc).__name__}: {exc}")
        return {"tool": tool_name, "status": "ABSTAIN", "error": str(exc),
                "matches": [], "budget": b.snapshot()}


# Back-compat / feature-branch style aliases.
def spec_search(*args, **kwargs):
    return spec_lookup(*args, **kwargs)


def code_lookup(*args, **kwargs):
    return code_search(*args, **kwargs)
