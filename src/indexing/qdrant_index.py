"""Qdrant mirror (Phase 1 optional): dense+BM25 payloads with metadata filters (spec §11).

Requires qdrant-client + running Qdrant. Local HybridIndex remains the default;
this module is used by ops to push the same canonical chunks to Qdrant.
"""
from __future__ import annotations

from ..config.settings import settings

COLLECTION_SCHEMA = {
    "vectors": {"size": 0, "distance": "Cosine"},  # size set at upload from local matrix width
    "payload": ["platform", "autosar_release", "module", "document_type",
                "page_start", "requirement_ids", "api_names", "chunk_kind", "document_id",
                "tenant_id", "project_id", "workspace_id", "vendor_scope",
                "data_classification", "artifact_type"],
    # Mandatory on every query: never search without tenant and workspace scope.
    "required_filters": ["tenant_id", "workspace_id"],
}


def build_mandatory_filter(ctx) -> dict:
    """Server-side mandatory Qdrant filter. Raises if tenant scope missing (default-deny)."""
    tenant = getattr(ctx, "tenant_id", "") if not isinstance(ctx, dict) else ctx.get("tenant_id", "")
    if not tenant:
        raise PermissionError("mandatory tenant_id filter missing — query denied")
    f: dict = {"tenant_id": tenant}
    proj = getattr(ctx, "project_id", None) if not isinstance(ctx, dict) else ctx.get("project_id")
    ws = getattr(ctx, "workspace_id", None) if not isinstance(ctx, dict) else ctx.get("workspace_id")
    if proj:
        f["project_id"] = proj
    if ws:
        f["workspace_id"] = ws
    return f


# Payloads written before the workspace default was aligned carry "" instead of
# the deployment default (see collections.payload_for). The default-workspace
# filter matches both so existing points stay reachable during the transition.
LEGACY_EMPTY_WORKSPACE = ""


def build_workspace_filter(ctx) -> dict:
    """Mandatory workspace payload filter (FR-019: no cross-workspace leakage).

    Always returns a workspace_id predicate. Callers without a request workspace
    (legacy tenant-only callers) are scoped to the deployment default workspace
    instead of searching the whole collection. This is the same default that
    ``collections.payload_for`` writes.
    """
    ws = getattr(ctx, "workspace_id", None) if not isinstance(ctx, dict) else ctx.get("workspace_id")
    return {"workspace_id": ws or settings.default_workspace}


def _workspace_match(value: str):
    from qdrant_client.models import MatchAny, MatchValue
    if value == settings.default_workspace:
        return MatchAny(any=[settings.default_workspace, LEGACY_EMPTY_WORKSPACE])
    return MatchValue(value=value)


def search(client, collection: str, vector: list[float], ctx, limit: int = 10,
           extra_filter: dict | None = None) -> list:
    """Tenant-enforced search wrapper. Mandatory filter cannot be overridden by callers."""
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    # The workspace predicate is merged after the tenant filter and can never be
    # dropped or overridden by a caller-supplied extra_filter.
    must = {**build_mandatory_filter(ctx), **build_workspace_filter(ctx)}
    if extra_filter:
        for k in ("tenant_id", "project_id", "workspace_id"):
            if k in extra_filter and extra_filter[k] != must.get(k, extra_filter[k]):
                raise PermissionError(f"client filter override denied for '{k}'")
        must = {**must, **{k: v for k, v in extra_filter.items() if k not in must}}
    qfilter = Filter(must=[
        FieldCondition(key=k, match=_workspace_match(v) if k == "workspace_id"
                       else MatchValue(value=v))
        for k, v in must.items()])
    res = client.query_points(collection_name=collection, query=vector, query_filter=qfilter, limit=limit)
    return res.points
