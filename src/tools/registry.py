"""Global tool registry for agent tools (spec_lookup, code_search)."""
from __future__ import annotations

from .base import REGISTRY, ToolRegistry, ToolSpec

_STR = {"type": "string"}
_INT = {"type": "integer"}


def _schema(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


def build_registry() -> ToolRegistry:
    reg = ToolRegistry()
    from .spec_lookup import spec_lookup
    from .code_search import code_search

    def _spec_lookup(**kw):
        return spec_lookup(**kw)

    def _code_search(**kw):
        return code_search(**kw)

    for name in ("spec_lookup", "spec.lookup"):
        reg.register(ToolSpec(name=name, description="Look up specification evidence.",
                             parameters=_schema({"query": _STR, "top_k": _INT}, ["query"]),
                             fn=_spec_lookup, tags=["spec", "retrieval"]))
    for name in ("code_search", "code.search"):
        reg.register(ToolSpec(name=name, description="Search code for a symbol or text.",
                             parameters=_schema({"query": _STR, "top_k": _INT}, ["query"]),
                             fn=_code_search, tags=["code", "search"]))
    return reg


def install() -> ToolRegistry:
    reg = build_registry()
    for spec in reg.specs():
        if REGISTRY.get(spec.name) is None:
            REGISTRY.register(spec)
    return REGISTRY
