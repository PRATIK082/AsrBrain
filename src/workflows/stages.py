"""Staged orchestration with streaming events (Part G). The existing deterministic
router stays the engine; this layer wraps it in workflow stages emitting
status/evidence/token/complete events (Part D contract). No LangGraph/LlamaIndex
dependency — stages are explicit and cancellable.
"""
from __future__ import annotations
from typing import Iterator
from ..retrieval.pipeline import RetrievalPipeline
from ..retrieval.clarify import missing_slots, clarification_question

try:  # observability is optional
    from ..observability.tracing import span as _obs_span, record_latency as _obs_record_latency
    from ..observability.logging import get_logger as _obs_get_logger, log_stage as _obs_log_stage
except Exception:  # pragma: no cover
    _obs_span = None
    _obs_record_latency = None
    _obs_get_logger = None
    _obs_log_stage = None
from ..generation.answer import (generate as _generate, attribute_chunk_citations,
                                 contract_citations, contract_outcome)
from ..generation.providers import ProviderSpec, stream as _stream_tokens
from ..generation.prompts import build_prompt
from ..generation.verification import verify, confidence_score, abstain_message
from ..generation.citations import citation_block
from ..retrieval.graph import extract_edges

STAGES = ["query_understanding", "retrieval_planning", "text_retrieval", "table_retrieval",
          "graph_retrieval", "fusion_rerank", "expansion_compression", "answer_drafting",
          "citation_validation", "confidence"]


def run_staged(pipe: RetrievalPipeline, query: str, spec: ProviderSpec | None = None,
               cancel: dict | None = None, known_slots: dict | None = None,
               top_k: int = 0, history: list[dict] | None = None,
               allowed_doc_ids: set | None = None) -> Iterator[dict]:
    """Yield event dicts: status | clarify | evidence | token | complete."""
    from ..retrieval.query_understanding import parse  # noqa: F401 (stage marker)
    from ..retrieval.normalize import correct_query
    from .suggest import suggest
    cancel = cancel or {}
    # multi-turn: carry the previous exchange into retrieval so follow-ups reuse
    # session context instead of re-deriving everything from scratch
    retrieval_query = query
    if history:
        last_user = next((m.get("content", "") for m in reversed(history)
                          if m.get("role") == "user"), "")
        last_asst = next((m.get("content", "") for m in reversed(history)
                          if m.get("role") == "assistant"), "")
        if last_user and last_user != query:
            retrieval_query = f"{query} [context: {last_user[:200]} | {last_asst[:300]}]"
    # spell-tolerant input: auto-correct before anything else, keep the record
    corrected, corrections = correct_query(retrieval_query)
    if corrections:
        yield {"event": "status", "stage": "normalizing",
               "message": "Interpreted as: “" + corrected + "”",
               "corrections": corrections}
        query = corrected
    # generation/abstain text uses the clean question; retrieval keeps the context tail
    display_query = query.split(" [context:")[0]
    yield {"event": "status", "stage": "query_understanding",
           "message": "Identifying release, platform, module, and intent"}
    if cancel.get("stop"):
        return
    # Plan first, retrieve after the clarify gate: the confirmed slots (release /
    # platform / module the user just picked) must constrain retrieval. Retrieving
    # with the raw plan and patching the dict afterwards answered from stale
    # evidence — including empty evidence after a clarification round.
    plan_obj = pipe.plan_for(query)
    if known_slots:
        for k in ("releases", "platforms", "modules"):
            if known_slots.get(k):
                setattr(plan_obj, k, list(known_slots[k]))
        if known_slots.get("releases"):
            plan_obj.release_mode = "exact" if len(known_slots["releases"]) == 1 else "comparison"
    plan = plan_obj.model_dump()
    # clarification gate (req. 1): ask back only when corpus actually spans versions
    try:
        corpus_releases = sorted({c.get("autosar_release", "") for c in pipe.chunks if c.get("autosar_release")})
        corpus_platforms = sorted({c.get("platform", "") for c in pipe.chunks if c.get("platform")})
    except Exception:
        corpus_releases, corpus_platforms = [], []
    missing = missing_slots(plan, corpus_releases, corpus_platforms)
    # NOTE: plan here is a dict (model_dump); clarify helpers accept dicts.
    if missing and not (known_slots and known_slots.get("skip_clarify")):
        yield {"event": "clarify", "missing": missing,
               "detected_modules": plan.get("modules", []),
               "question": clarification_question(plan, missing),
               "plan": plan}
        return
    yield {"event": "status", "stage": "retrieval_planning",
           "message": f"Intent: {plan.get('intent')} · releases: {plan.get('releases') or 'auto'} · modules: {plan.get('modules') or 'auto'}",
           "plan": plan}
    if cancel.get("stop"):
        return
    import time as _obs_time
    _ret_start = _obs_time.perf_counter()
    if _obs_span is not None:
        with _obs_span("retrieval", attributes={"query": str(query)[:120]}):
            ret = pipe.retrieve(query, top_k_final=top_k or 0, plan=plan_obj,
                                allowed_doc_ids=allowed_doc_ids)
    else:
        ret = pipe.retrieve(query, top_k_final=top_k or 0, plan=plan_obj,
                            allowed_doc_ids=allowed_doc_ids)
    _ret_ms = (_obs_time.perf_counter() - _ret_start) * 1000.0
    if _obs_record_latency is not None:
        try:
            _obs_record_latency("retrieval", _ret_ms)
        except Exception:
            pass
    if _obs_log_stage is not None:
        try:
            _logger = _obs_get_logger("asrbrain.workflow") if _obs_get_logger else None
            _obs_log_stage(_logger, "retrieval", candidates=len(ret.get("evidence", [])),
                           retrieval_score=ret.get("retrieval_score"), latency_ms=round(_ret_ms, 1))
        except Exception:
            pass
    plan = ret["plan"]
    evidence = ret["evidence"]
    for branch in ("text_retrieval", "table_retrieval", "graph_retrieval", "fusion_rerank",
                   "expansion_compression"):
        yield {"event": "status", "stage": branch,
               "message": {"text_retrieval": "Dense+BM25 candidates scored",
                           "table_retrieval": "Table/figure stores checked",
                           "graph_retrieval": "Module/API relationship edges traversed",
                           "fusion_rerank": f"RRF fused, reranked to {len(evidence)}",
                           "expansion_compression": "Parent contexts merged, passages compressed"}[branch]}
        if cancel.get("stop"):
            return
    for i, c in enumerate(evidence, 1):
        yield {"event": "evidence", "source_id": c["chunk_id"], "source_pdf": c.get("source_pdf", ""),
               "page": c.get("page_start"), "section": f"{c.get('section_number','')} {c.get('section_title','')}".strip(),
               "release": c.get("autosar_release", ""), "platform": c.get("platform", ""),
               "module": c.get("module", ""), "requirement_ids": c.get("requirement_ids", [])[:5],
               "snippet": (c.get("compressed") or c.get("normalized_text", ""))[:400],
               "relevance": c.get("rerank_score", 0.0), "label": f"E{i}"}
    yield {"event": "status", "stage": "answer_drafting", "message": "Drafting cited answer"}
    comparison = plan.get("release_mode") == "comparison"
    import time as _t
    _gen_start = _t.perf_counter()
    if _obs_span is not None:
        with _obs_span("generation", attributes={"intent": str(plan.get("intent", ""))[:60],
                                                "evidence": len(evidence)}):
            gen = _generate(display_query, evidence, comparison, spec, intent=plan.get("intent", ""))
    else:
        gen = _generate(display_query, evidence, comparison, spec, intent=plan.get("intent", ""))
    _gen_ms = (_t.perf_counter() - _gen_start) * 1000.0
    if _obs_record_latency is not None:
        try:
            _obs_record_latency("generation", _gen_ms)
        except Exception:
            pass
    if _obs_log_stage is not None:
        try:
            _logger = _obs_get_logger("asrbrain.workflow") if _obs_get_logger else None
            _obs_log_stage(_logger, "generation", llm=gen.get("llm", "?"),
                           latency_ms=round(_gen_ms, 1))
        except Exception:
            pass
    draft = gen["draft"]
    # stream draft tokens (real provider stream when available, else chunked replay)
    if spec is not None:
        streamed = "".join(_stream_tokens(build_prompt(display_query, evidence, comparison,
                                                        plan.get("intent", "")), spec))
        tokens_text = streamed or draft
    else:
        tokens_text = draft
    step = 120
    for j in range(0, len(tokens_text), step):
        if cancel.get("stop"):
            yield {"event": "status", "stage": "cancelled", "message": "Generation stopped by user"}
            return
        yield {"event": "token", "text": tokens_text[j:j + step]}
    yield {"event": "status", "stage": "citation_validation", "message": "Validating claims against evidence"}
    verification = verify(tokens_text, evidence, plan)
    # A chunk cited once at the end covers every sentence quoted from it; the
    # attributed verification is what the outcome and confidence are based on.
    attributed = attribute_chunk_citations(tokens_text, evidence, verification)
    conf = confidence_score(ret["retrieval_score"], evidence, attributed, plan)
    outcome, missing = contract_outcome(display_query, tokens_text, evidence, attributed, conf)
    # One citation-repair pass: evidence was retrieved but the draft could not be
    # grounded (typically cut at the response-length cap before its first [E#]).
    # A rewrite with an explicit citation instruction and more room is better than
    # discarding a retrievable answer; the first draft stays when the repair is no
    # better (no extra coverage and still an abstain).
    if outcome == "ABSTAIN" and evidence:
        repair = ("Rewrite the answer. Every sentence must end with the [E#] label of the "
                  "evidence it comes from; drop any statement you cannot cite. Be concise.")
        repair_query = f"{display_query}\n\n{repair}"
        from ..config.settings import settings as _settings
        _cap = _settings.llm_num_predict
        _settings.llm_num_predict = max(_cap, 800)
        try:
            gen2 = _generate(repair_query, evidence, comparison, spec,
                             intent=plan.get("intent", ""))
        finally:
            _settings.llm_num_predict = _cap
        tokens2 = gen2.get("draft") or ""
        verification2 = verify(tokens2, evidence, plan)
        attributed2 = attribute_chunk_citations(tokens2, evidence, verification2)
        conf2 = confidence_score(ret["retrieval_score"], evidence, attributed2, plan)
        outcome2, missing2 = contract_outcome(display_query, tokens2, evidence, attributed2, conf2)
        if (outcome2 != "ABSTAIN"
                or attributed2["citation_coverage"] > attributed["citation_coverage"]):
            tokens_text, attributed, conf, outcome, missing = (
                tokens2, attributed2, conf2, outcome2, missing2)
    from ..generation.answer import CUT_NOTICE, was_cut_off
    if outcome == "ABSTAIN":
        final = abstain_message(display_query, plan, evidence,
                                cut_off=was_cut_off(tokens_text))
    else:
        notice = ("\n\n" + CUT_NOTICE) if was_cut_off(tokens_text) else ""
        final = (contract_citations(tokens_text, evidence) + notice
                 + "\n\n## Sources\n" + citation_block(evidence))
    try:
        edges = [e.model_dump() for e in extract_edges(evidence)]
    except Exception:
        edges = []
    plan["normalized_query"] = query
    plan["corrections"] = [{"from": a, "to": b} for a, b in corrections]
    yield {"event": "complete", "answer": final, "outcome": outcome, "missing": missing,
           "confidence": conf["confidence"],
           "level": conf["level"], "citation_coverage": attributed["citation_coverage"],
           "evidence_coverage": conf["evidence_coverage"],
           "claim_support_rate": attributed["claim_support_rate"],
           "followups": suggest(plan, evidence),
           "trace": {"intent": plan.get("intent"), "release_mode": plan.get("release_mode"),
                     "releases": plan.get("releases"), "candidates": len(evidence),
                     "retrieval_score": ret["retrieval_score"], **conf},
           "graph": edges, "plan": plan, "llm": gen.get("llm", "?")}
