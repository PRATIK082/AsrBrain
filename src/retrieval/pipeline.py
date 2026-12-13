"""Retrieval pipeline: plan -> filter -> hybrid channels -> fuse -> rerank -> expand.

Every stage is behind a feature flag (``src/retrieval/flags.py``) so ablations on the
golden set decide what stays. The design points:

* **exact-ID fast path** — a query that names a requirement id, an API name or an ECUC
  parameter retrieves the chunks that carry it directly, without waiting for the scorers.
  A post-hoc rerank boost alone cannot recover a chunk the channels never returned.
* **the rewrite is used** — the corrected query form is scored and fused together with
  the original instead of being thrown away.
* **the corrective loop** — when the evidence is too thin the query is retried without
  the module constraint before the system gives up.
* **per-intent weighted fusion** — both channels are min-max normalised per intent, so
  the fused score weighs against the overlap and exact-identifier signals on the same
  scale (raw RRF values around 0.02 carried almost none of the final ranking).
"""
from __future__ import annotations

import re

import numpy as np

from ..config.settings import settings
from ..indexing.hybrid import HybridIndex
from ..schema.queries import QueryPlan
from ..system.context import get_workspace_id
from .context import compress, order_evidence, parent_expand
from .flags import RetrievalFlags, default_flags
from .fusion import normalise_scores, rrf, weighted_fusion
from .metadata_filter import apply_filters_ex
from .query_rewriting import rewrite
from .query_understanding import parse
from .reranking import rerank

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def _chunk_workspace(chunk: dict) -> str:
    """Workspace of a chunk; rows written before workspace scoping belong to the default."""
    return chunk.get("workspace_id") or settings.default_workspace


def _scoped_graph(canonical_db: str, evidence: list[dict],
                  workspace_id: str | None = None) -> list[dict]:
    """Graph expansion constrained to one workspace (FR-019, T026).

    ``graph.query.evidence_graph`` applies the graph workspace predicate to every
    node/edge lookup; rows written before workspace scoping belong to the
    deployment default (the same backward-compatibility rule as the predicate).
    """
    from ..graph.query import evidence_graph as _eg

    return _eg(canonical_db, evidence,
               workspace_id=workspace_id or get_workspace_id())


class RetrievalPipeline:
    def __init__(self, index: HybridIndex, chunks: list[dict],
                 flags: RetrievalFlags | None = None):
        self.index = index
        self.chunks = chunks
        self.flags = flags or default_flags()
        self.by_id = {c["chunk_id"]: c for c in chunks}
        self._exact_index = self._build_exact_index()

    # ------------------------------------------------------------------ planning
    def plan_for(self, query: str) -> QueryPlan:
        """The query plan, without retrieving anything.

        The clarify gate needs the plan and the corpus statistics but not the evidence, so
        that a clarification no longer pays for a full retrieval that is then discarded.
        """
        return parse(query)

    # ------------------------------------------------------------------ exact path
    def _build_exact_index(self) -> dict[str, list[str]]:
        """identifier (lower-cased) -> chunk ids that carry it."""
        index: dict[str, list[str]] = {}
        for c in self.chunks:
            for field in ("requirement_ids", "api_names", "ecu_parameters"):
                for ident in (c.get(field) or []):
                    key = str(ident).lower()
                    index.setdefault(key, []).append(c["chunk_id"])
        return index

    def _exact_candidates(self, plan: QueryPlan, pool_ids: set[str]) -> list[str]:
        """Chunk ids that carry an identifier named in the query."""
        if not self.flags.exact_id_fast_path:
            return []
        wanted: list[str] = []
        for ident in (list(plan.requirement_ids or []) + list(plan.api_names or [])
                      + list(plan.configuration_parameters or [])):
            key = str(ident).lower()
            if len(key) < 4:
                continue
            wanted.extend(self._exact_index.get(key, []))
            # the signal extractor sometimes stores a truncated identifier ("PRS_E2E_"),
            # so a prefix of a whole query token also counts
            if key.endswith("_"):
                for other, ids in self._exact_index.items():
                    if other.startswith(key) and other != key:
                        wanted.extend(ids)
        seen: set[str] = set()
        out: list[str] = []
        for cid in wanted:
            if cid in seen or cid not in pool_ids:
                continue
            seen.add(cid)
            out.append(cid)
        return out

    # ------------------------------------------------------------------ channels
    def _channel_scores(self, queries: list[str]) -> tuple[dict[str, float], dict[str, float]]:
        """Best dense and BM25 score per chunk id over the query variants."""
        ids = self.index.chunk_ids
        n = len(ids)
        dense = np.zeros(n)
        bm25 = np.zeros(n)
        # CombMAX across query variants: a chunk scoring high on ANY variant keeps
        # its high score. A mean would let the original phrasing drown out the
        # expansion variant (and vice versa) — each variant is a different way of
        # saying the same need, so the best match wins, they don't vote.
        for q in queries:
            if self.flags.use_dense:
                dense = np.maximum(dense, self.index.dense_scores(q))
            if self.flags.use_bm25:
                bm25 = np.maximum(bm25, self.index.bm25_scores(q))
        pool = settings.fusion_pool
        dense_rank = np.argsort(-dense)[:pool]
        bm25_rank = np.argsort(-bm25)[:pool]
        dense_scores = {ids[i]: float(dense[i]) for i in dense_rank}
        bm25_scores = {ids[i]: float(bm25[i]) for i in bm25_rank}
        return dense_scores, bm25_scores

    def _fuse(self, dense_scores: dict[str, float], bm25_scores: dict[str, float],
              plan: QueryPlan) -> dict[str, float]:
        if self.flags.fusion == "rrf":
            # RRF works on ranks; the dense and BM25 channel scores are turned into rank
            # lists and the result is min-max normalised so that the reranker can weigh it
            # against the other two signals on the same scale.
            def to_ranks(scores: dict[str, float]) -> list[str]:
                return [cid for cid, _ in sorted(scores.items(), key=lambda kv: -kv[1])]
            fused = rrf([to_ranks(bm25_scores), to_ranks(dense_scores)], k=settings.rrf_k)
            return normalise_scores(fused)
        return weighted_fusion(bm25_scores, dense_scores, plan.intent)

    # ------------------------------------------------------------------ one release
    def _retrieve_release(self, release: str, queries: list[str], plan: QueryPlan,
                          top_k_final: int, allowed_doc_ids: set | None = None,
                          workspace_id: str | None = None) -> tuple[list[dict], dict]:
        # Workspace is a hard constraint on every channel (FR-019): the corpus
        # handed to the metadata filter, and the by-id view used for candidate
        # re-checks and parent expansion, contain this workspace's chunks only.
        ws = workspace_id or get_workspace_id()
        corpus = [c for c in self.chunks if _chunk_workspace(c) == ws]
        by_id = {c["chunk_id"]: c for c in corpus}
        pool, filter_trace = apply_filters_ex(corpus, plan, release_override=release,
                                               flags=self.flags,
                                               allowed_doc_ids=allowed_doc_ids)
        filter_trace["workspace_id"] = ws
        pool_ids = {c["chunk_id"] for c in pool}
        dense_scores, bm25_scores = self._channel_scores(queries)
        fused = self._fuse(dense_scores, bm25_scores, plan)

        exact_ids = self._exact_candidates(plan, pool_ids)
        for cid in exact_ids:
            fused[cid] = max(fused.get(cid, 0.0), self.flags.exact_id_weight)

        cands = []
        for cid, score in sorted(fused.items(), key=lambda kv: -kv[1])[: settings.rerank_pool]:
            # The metadata filter is a hard constraint, not a suggestion: channel scores
            # are computed over the whole corpus, so candidates must be re-checked
            # against the pool. (A release-excluded chunk was leaking back in here.)
            if cid not in pool_ids:
                continue
            chunk = by_id.get(cid)
            if chunk is None:
                continue
            cands.append({**chunk, "fused_score": round(float(score), 5),
                          "exact_hit": cid in set(exact_ids)})

        ranked = (rerank(queries[0], cands, top_n=settings.rerank_pool, flags=self.flags)
                  if self.flags.use_rerank else cands)
        expanded = parent_expand(ranked, by_id) if self.flags.parent_expand else ranked
        final = expanded[:top_k_final]
        if self.flags.order_model_last:
            final = order_evidence(final)
        _max_chars = 3000 if getattr(plan, "intent", "") == "configuration" else 1500
        for c in final:
            c["compressed"] = compress(c.get("normalized_text", ""), queries[0],
                                       max_chars=_max_chars)
        filter_trace["exact_candidates"] = len(exact_ids)
        return final, filter_trace

    # ------------------------------------------------------------------ corrective
    def _corrective(self, queries: list[str], plan: QueryPlan, evidence: list[dict],
                    top_k_final: int, allowed_doc_ids: set | None = None,
                    workspace_id: str | None = None) -> list[dict]:
        """Retry with the module constraint dropped before giving up (§6.2)."""
        if len(evidence) >= self.flags.corrective_min_evidence:
            return evidence
        relaxed = self.flags.with_overrides(module_filter=False)
        saved = self.flags
        try:
            self.flags = relaxed
            retry, _ = self._retrieve_release("", queries, plan, top_k_final,
                                             allowed_doc_ids=allowed_doc_ids,
                                             workspace_id=workspace_id)
        finally:
            self.flags = saved
        if len(retry) > len(evidence):
            return retry
        return evidence

    # ------------------------------------------------------------------ public
    def retrieve(self, query: str, top_k_final: int = 0, plan: QueryPlan | None = None,
                 allowed_doc_ids: set | None = None, multi_hop_active: bool = False,
                 workspace_id: str | None = None) -> dict:
        plan = plan or self.plan_for(query)
        # Workspace scope for this retrieval: explicit argument, else the
        # request/tool context, else the deployment default (FR-019).
        ws = workspace_id or get_workspace_id()
        top_k_final = top_k_final or settings.final_evidence
        if getattr(plan, "intent", None) == "configuration":
            top_k_final = int(top_k_final * 1.5)

        # Optional LLM-assisted refinement (generic, opt-in via flag).
        _refined_kw_string = ""
        if getattr(self.flags, "use_llm_refinement", False):
            try:
                from .query_refiner import refine as _refine
                profile = _refine(query)
                kws = [k for k in (profile.get("keywords") or []) if k and k.lower() not in query.lower()]
                _refined_kw_string = " ".join(dict.fromkeys(kws)) if kws else ""
                for m in (profile.get("modules") or []):
                    if m and m not in (plan.modules or []):
                        plan.modules.append(m)
            except Exception:
                _refined_kw_string = ""

        # Multi-hop decomposition (opt-in): split comparison/multi-module queries into
        # independent sub-retrievals and merge their evidence.
        _subqueries: list[str] = [query]
        if (getattr(self.flags, "use_multi_hop", False) and not multi_hop_active):
            try:
                from .multi_hop import decompose_query as _decompose
                _subqueries = _decompose(query, plan) or [query]
            except Exception:
                _subqueries = [query]

        queries = [query]
        if _refined_kw_string:
            queries.append(_refined_kw_string)
        if self.flags.use_rewrite:
            rw = rewrite(plan)  # alias/registry expansions, not free text
            norm_q = plan.normalized_query
            if norm_q and norm_q != query:
                queries.append(norm_q)
            # The module/API/requirement expansions were built but never scored.
            # Append them as ONE extra variant (terms not already in the query) so
            # domain phrasing ("sw component") also matches document vocabulary
            # ("software component", "runnable") without drowning the original.
            extra = [t for t in rw.get("lexical_queries", [])
                     if t and t.lower() not in query.lower()
                     and query.lower() not in t.lower()]
            if extra:
                queries.append(" ".join(dict.fromkeys(extra)))

        per_rel: dict[str, int] = {}
        filter_traces: list[dict] = []
        if plan.release_mode == "comparison" and plan.releases:
            merged: list[dict] = []
            seen: set[str] = set()
            for release in plan.releases:
                rel_evidence, trace = self._retrieve_release(release, queries, plan, top_k_final,
                                                            allowed_doc_ids=allowed_doc_ids,
                                                            workspace_id=ws)
                per_rel[release] = len(rel_evidence)
                filter_traces.append(trace)
                for i in range(top_k_final):
                    if i < len(rel_evidence) and rel_evidence[i]["chunk_id"] not in seen:
                        seen.add(rel_evidence[i]["chunk_id"])
                        merged.append(rel_evidence[i])
            evidence = merged[:top_k_final]
        else:
            evidence, trace = self._retrieve_release("", queries, plan, top_k_final,
                                                    allowed_doc_ids=allowed_doc_ids,
                                                    workspace_id=ws)
            filter_traces.append(trace)

        # Multi-hop merge (opt-in): retrieve additional subqueries and merge unique evidence.
        if (getattr(self.flags, "use_multi_hop", False) and not multi_hop_active
                and len(_subqueries) > 1):
            seen_ids = {c.get("chunk_id") for c in (evidence or [])}
            merged = list(evidence or [])
            for sq in _subqueries[1:]:
                try:
                    sub = self.retrieve(sq, top_k_final=top_k_final, plan=None,
                                       allowed_doc_ids=allowed_doc_ids,
                                       multi_hop_active=True, workspace_id=ws)
                    for c in (sub.get("evidence") or []):
                        if c.get("chunk_id") not in seen_ids:
                            seen_ids.add(c.get("chunk_id"))
                            merged.append(c)
                except Exception:
                    continue
            evidence = merged[:top_k_final]

        if self.flags.corrective_loop:
            evidence = self._corrective(queries, plan, evidence, top_k_final,
                                       allowed_doc_ids=allowed_doc_ids, workspace_id=ws)

        retrieval_score = (float(np.mean([c.get("rerank_score", 0) for c in evidence]))
                           if evidence else 0.0)
        try:
            from .multi_hop import detect_conflicts as _dc
            _conflicts = _dc(evidence)
        except Exception:
            _conflicts = []
        try:
            from ..config.settings import settings as _gs
            _graph = _scoped_graph(_gs.canonical_db, evidence, ws)
        except Exception:
            _graph = []
        return {"plan": plan.model_dump(), "rewrites": getattr(plan, "corrections", []),
                "workspace_id": ws,
                "evidence": evidence, "per_release": per_rel,
                "retrieval_score": round(retrieval_score, 4),
                "filter_trace": filter_traces,
                "flags": self.flags.as_dict(),
                "query_variants": queries,
                "conflicts": _conflicts,
                "graph": _graph}
