"""Ollama + cloud generation with deterministic fallback (works without any LLM).

Every draft is classified under the evidence-only contract (spec 001, T027;
constitution Principle I): ANSWERED with a confidence, PARTIAL naming what is
missing, or ABSTAIN naming the source that would be needed. A draft that carries
an exact token (ID, API name, enum, number, unit) absent from the cited evidence
is reported as PARTIAL with that token named as missing - never silently
returned as ANSWERED, and never withheld as a full ABSTAIN when the answer is
otherwise grounded.
"""
from __future__ import annotations
import re
import time
import httpx
from ..config.settings import settings, TOKEN_CAPS
from ..schema.evidence import citation_label, exact_token_guard, evidence_text
from .prompts import build_prompt
from .providers import ProviderSpec, complete as _provider_complete
from .verification import confidence_score, split_claims, verify

# A draft that does not end with terminal punctuation was cut by the token cap.
_TERMINAL_RE = re.compile(r"[.!?…;:\"'”’)>\]}]$")


def was_cut_off(draft: str) -> bool:
    """True when a draft ends mid-sentence — i.e. the length cap truncated it."""
    s = (draft or "").strip()
    if not s:
        return False
    return _TERMINAL_RE.search(s) is None


CUT_NOTICE = ("> Answer reached the response length cap and may be incomplete — "
              "pick Detailed length for the full procedure.")


def ollama_available() -> tuple[bool, str]:
    try:
        r = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=5.0)
        return (r.status_code == 200, "Connected" if r.status_code == 200 else f"HTTP {r.status_code}")
    except Exception as e:
        return False, str(e)


def available_models() -> list[str]:
    try:
        r = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=5.0)
        return [m.get("name", "") for m in r.json().get("models", [])]
    except Exception:
        return []


def pick_model() -> str:
    models = available_models()
    if not models:
        return settings.llm_model
    if settings.llm_model in models:
        return settings.llm_model
    # prefer same-size instruct models, else first available (avoids hanging on a missing pull)
    return models[0]


def extractive_fallback(query: str, evidence: list[dict], note: str = "") -> str:
    """No-LLM path: never hallucinates. Shows a short reason and source list only."""
    lines = ["## Direct answer (extractive fallback — no LLM available)", ""]
    if note:
        lines.append(f"**Reason:** {note}")
        lines.append("")
    lines.append("No LLM was available to synthesize an answer from the retrieved evidence. "
                 "The sources below are the best matches; connect an LLM (Ollama or cloud) "
                 "for a synthesized, cited answer.")
    lines.append("")
    lines.append("## Sources")
    for i, c in enumerate(evidence[:8], start=1):
        snippet = (c.get("compressed") or c.get("normalized_text") or "")[:240].replace("\n", " ")
        lines.append(f"[E{i}] {c.get('source_pdf')} p.{c.get('page_start')}-{c.get('page_end')} "
                     f"({c.get('autosar_release') or 'unknown'}/{c.get('platform') or 'unknown'})")
        if snippet:
            lines.append(f"    {snippet}")
    return "\n".join(lines)


def default_spec() -> ProviderSpec:
    """Local-first default; model auto-resolved to an installed Ollama model."""
    return ProviderSpec(kind="ollama", model=pick_model(),
                        base_url=settings.ollama_base_url,
                        timeout_s=settings.ollama_timeout_s)


def _record_usage(model: str, kind: str, start: float, prompt_chars: int) -> None:
    try:
        import sqlite3
        import uuid
        from datetime import datetime, timezone
        conn = sqlite3.connect(settings.canonical_db)
        conn.execute("INSERT INTO model_usage(usage_id,model,kind,latency_ms,prompt_chars,created_at) VALUES (?,?,?,?,?,?)",
                     ("mu-" + uuid.uuid4().hex[:12], model, kind,
                      round((time.time() - start) * 1000, 1), prompt_chars,
                      datetime.now(timezone.utc).isoformat()))
        conn.commit()
        conn.close()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Evidence-only answer contract (T027, FR-007; constitution Principle I)
# ---------------------------------------------------------------------------
ANSWERED = "ANSWERED"
PARTIAL = "PARTIAL"
ABSTAIN = "ABSTAIN"
OUTCOMES = (ANSWERED, PARTIAL, ABSTAIN)

#: Authority ladder for conflicting sources (Principle I): Standard > project > code.
AUTHORITY_RANK = {"standard": 3, "project": 2, "code": 1}
_PROJECT_DOC_TYPES = frozenset({"arxml", "config", "diagram"})


def source_authority(chunk: dict) -> str:
    """Classify one source on the authority ladder Standard > project > code."""
    doc_type = (chunk.get("document_type") or "").strip().lower()
    if doc_type == "code":
        return "code"
    if doc_type in _PROJECT_DOC_TYPES or (chunk.get("chunk_id") or "").startswith("ps-"):
        return "project"
    return "standard"


def detect_source_conflicts(evidence: list[dict]) -> list[dict]:
    """Conflicts between sources, each side ordered by authority.

    Reuses the existing release-overlap detector and adds the authority ranking
    the constitution requires, so conflicting sources are shown side by side
    instead of being merged silently.
    """
    from ..retrieval.multi_hop import detect_conflicts

    conflicts: list[dict] = []
    for conflict in detect_conflicts(evidence):
        sides = []
        for release in conflict.get("releases", []):
            chunks = [c for c in evidence
                      if (c.get("autosar_release") or "unknown") == release]
            authority = max((source_authority(c) for c in chunks),
                            key=lambda a: AUTHORITY_RANK[a], default="standard")
            sides.append({"release": release, "authority": authority,
                          "sources": sorted({c.get("source_pdf") or "" for c in chunks}),
                          "pages": sorted({c.get("page_start") for c in chunks
                                           if c.get("page_start") is not None})})
        sides.sort(key=lambda s: -AUTHORITY_RANK.get(s["authority"], 0))
        conflicts.append({**conflict, "sides": sides,
                          "authority_order": [s["authority"] for s in sides]})
    return conflicts


def render_conflicts(conflicts: list[dict]) -> str:
    """Markdown block showing each conflict with its authority ranking."""
    if not conflicts:
        return ""
    lines = ["## Conflicts (authority: Standard > project > code)"]
    for conflict in conflicts:
        ids = ", ".join(conflict.get("requirement_ids") or [])
        lines.append(f"- Requirement {ids or '?'} appears in several sources:")
        for side in conflict.get("sides", []):
            src = ", ".join(s for s in side.get("sources", []) if s) or "unknown source"
            pages = f" p.{side['pages'][0]}" if side.get("pages") else ""
            lines.append(f"  - {side['authority']} ({side['release']}): {src}{pages}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Contract citations ([doc, version, section, page]) and chunk-level attribution
# ---------------------------------------------------------------------------
_E_LABEL_RE = re.compile(r"\[E(\d+)\]")
_WS_RE = re.compile(r"\s+")


def _ws_norm(text: str) -> str:
    return _WS_RE.sub(" ", text or "").strip().lower()


def contract_citations(draft: str, evidence: list[dict]) -> str:
    """Rewrite the model's ``[E{i}]`` labels to the contract ``[doc, version, section, page]``."""
    evidence = evidence or []

    def _label(match: re.Match) -> str:
        index = int(match.group(1)) - 1
        return (citation_label(evidence[index])
                if 0 <= index < len(evidence) else match.group(0))

    return _E_LABEL_RE.sub(_label, draft or "")


def attribute_chunk_citations(draft: str, evidence: list[dict],
                              verification: dict) -> dict:
    """Credit a chunk's trailing ``[E{i}]`` to every sentence of that chunk.

    ``verify`` keys a citation to the sentence that carries the label, so a draft
    that quotes a whole chunk and cites it once at the end loses its earlier
    sentences to "uncited". A sentence that appears verbatim in a chunk whose
    label is present in the draft is cited by that chunk; the returned
    verification counts it.
    """
    claims = split_claims(draft or "")
    verdicts = verification.get("verdicts") or []
    labelled = {int(n) for n in _E_LABEL_RE.findall(draft or "")}
    haystacks = {i: _ws_norm(evidence_text(evidence[i - 1]))
                 for i in labelled if 0 < i <= len(evidence or [])}
    if not claims or len(claims) != len(verdicts) or not haystacks:
        return verification
    adjusted: list[dict] = []
    changed = False
    for claim, verdict in zip(claims, verdicts):
        verdict = dict(verdict)
        if not verdict.get("evidence_ids"):
            needle = _ws_norm(claim)
            for index, hay in haystacks.items():
                if needle and needle in hay:
                    chunk = evidence[index - 1]
                    verdict.update(
                        evidence_ids=[chunk.get("chunk_id")
                                      or chunk.get("evidence_id") or f"E{index}"],
                        supported=True, citation_valid=True,
                        support_score=max(float(verdict.get("support_score") or 0.0), 0.4),
                        risk="medium")
                    changed = True
                    break
        adjusted.append(verdict)
    if not changed:
        return verification
    cited = {e for v in adjusted for e in (v.get("evidence_ids") or [])}
    enriched = dict(verification)
    enriched["verdicts"] = adjusted
    enriched["claim_support_rate"] = round(
        sum(1 for v in adjusted if v.get("supported")) / len(adjusted), 4)
    enriched["citation_coverage"] = round(
        sum(1 for v in adjusted if v.get("evidence_ids")) / len(adjusted), 4)
    enriched["evidence_cited"] = len(cited)
    return enriched


def contract_outcome(query: str, draft: str, evidence: list[dict],
                     verification: dict, confidence: dict) -> tuple[str, list[str]]:
    """Classify a draft under the evidence-only contract, at chunk citation granularity.

    * ANSWERED: evidence exists, every claim is cited and every exact token is
      supported by the evidence.
    * PARTIAL: some claims are uncited or an exact token (ID, API name, enum,
      number, unit) is absent from the evidence; ``missing`` names them.
    * ABSTAIN: no evidence or draft, no cited claim, or a low-confidence
      abstain. The exact-token guard never turns a grounded answer into a full
      abstention - an unverified token is reported as missing, not as grounds
      to withhold the whole answer (FR-007).
    """
    draft = (draft or "").strip()
    if not evidence or not draft:
        return ABSTAIN, [f"a document that covers: {query}"]
    if confidence.get("should_abstain") or verification.get("citation_coverage") == 0:
        return ABSTAIN, [f"a document that covers: {query}"]
    missing: list[str] = []
    guard = exact_token_guard(draft, evidence)
    if guard.unsupported:
        missing.append("verbatim evidence for: " + ", ".join(guard.unsupported[:8]))
    uncited = [v for v in verification.get("verdicts") or [] if not v.get("evidence_ids")]
    if uncited:
        missing.append(f"citations for {len(uncited)} claim(s), "
                       f"e.g. \"{(uncited[0].get('claim') or '')[:120]}\"")
    if missing:
        return PARTIAL, missing
    return ANSWERED, []


def _abstain_answer(missing: list[str]) -> str:
    """ABSTAIN text: names the needed source, never echoes ungrounded exact tokens."""
    needed = missing[0] if missing else "a source covering this question"
    if needed.startswith("verbatim evidence"):
        needed = ("the source document containing the exact identifiers or values "
                  "used in the draft")
    return ("ABSTAIN: I could not verify an answer from the workspace evidence.\n\n"
            f"Needed source: {needed}")


def evidence_contract(query: str, draft: str, evidence: list[dict], *,
                      retrieval_score: float = 0.0,
                      plan: dict | None = None) -> dict:
    """Classify a draft as ANSWERED / PARTIAL / ABSTAIN under the evidence-only contract.

    * ANSWERED: evidence exists, every claim is cited, and every exact token is
      supported; the returned ``confidence`` is included.
    * PARTIAL: evidence exists but some claims are uncited or exact tokens are
      not supported; ``missing`` names them.
    * ABSTAIN: no evidence, no draft, no cited claim, or a low-confidence
      abstain; ``missing`` names the source that would be needed. An ABSTAIN
      never returns the ungrounded draft as the answer.
    """
    plan = plan or {}
    draft = (draft or "").strip()
    evidence = evidence or []
    # The claim verifier keys evidence by chunk id; API-shaped evidence items
    # (contracts/api.md) may only carry document/section/page, so give each one a
    # stable key instead of failing.
    verifiable = [{**item, "chunk_id": item.get("chunk_id") or item.get("evidence_id")
                   or f"E{i + 1}"} for i, item in enumerate(evidence)]
    verification = verify(draft, verifiable, plan) if draft else {
        "verdicts": [], "claim_support_rate": 0.0, "citation_coverage": 0.0,
        "evidence_cited": 0, "evidence_total": len(evidence)}
    confidence = confidence_score(retrieval_score, evidence, verification, plan)
    guard = exact_token_guard(draft, evidence)
    conflicts = detect_source_conflicts(evidence)

    outcome, missing = contract_outcome(query, draft, evidence, verification, confidence)

    if outcome == ABSTAIN:
        answer = _abstain_answer(missing)
    else:
        answer = draft
        if missing:
            answer += "\n\n## Missing\n" + "\n".join(f"- {m}" for m in missing)
    conflict_block = render_conflicts(conflicts)
    if conflict_block:
        answer = f"{answer}\n\n{conflict_block}"
    return {"outcome": outcome, "answer": answer,
            "confidence": confidence["confidence"], "missing": missing,
            "conflicts": conflicts, "exact_tokens": guard.to_dict(),
            "verification": verification}


def generate(query: str, evidence: list[dict], comparison: bool = False,
             spec: ProviderSpec | None = None, intent: str = "",
             retrieval_score: float = 0.0,
             plan: dict | None = None) -> dict:
    start = time.time()

    def _contracted(out: dict) -> dict:
        out.update(evidence_contract(query, out.get("draft", ""), evidence,
                                     retrieval_score=retrieval_score, plan=plan))
        return out

    if spec is None:
        # legacy path: local Ollama default (keeps POST /query working unchanged)
        ok, msg = ollama_available()
        if not ok:
            _record_usage("fallback", "ollama", start, len(query))
            return _contracted({"draft": extractive_fallback(query, evidence, note=msg),
                                "llm": "fallback", "note": msg})
        out = _generate_ollama(query, evidence, comparison, intent=intent)
        _record_usage(out.get("llm", "ollama"), "ollama", start, len(query))
        return _contracted(out)
    if not evidence:
        _record_usage("fallback", spec.kind, start, len(query))
        return _contracted({"draft": extractive_fallback(query, evidence, note="no evidence"),
                            "llm": "fallback", "note": "no evidence"})
    prompt = build_prompt(query, evidence, comparison, intent=intent)
    draft, note = _provider_complete(prompt, spec)
    if draft:
        _record_usage(f"{spec.kind}:{spec.model}", spec.kind, start, len(prompt))
        return _contracted({"draft": draft, "llm": f"{spec.kind}:{spec.model}"})
    _record_usage("fallback", spec.kind, start, len(prompt))
    return _contracted({"draft": extractive_fallback(query, evidence, note=note),
                        "llm": "fallback", "note": note})


def _generate_ollama(query: str, evidence: list[dict], comparison: bool = False,
                   intent: str = "") -> dict:
    model = pick_model()
    prompt = build_prompt(query, evidence, comparison, intent)
    try:
        r = httpx.post(f"{settings.ollama_base_url}/api/generate",
                        json={"model": model, "prompt": prompt, "stream": False,
                              "options": {"temperature": 0.2, "num_ctx": TOKEN_CAPS.get("num_ctx", 8192), "top_p": 0.9,
                                          "num_predict": settings.llm_num_predict}},
                       timeout=settings.ollama_timeout_s)
        if r.status_code == 200:
            return {"draft": r.json().get("response", ""), "llm": model}
        return {"draft": extractive_fallback(query, evidence, note=f"HTTP {r.status_code}"), "llm": "fallback",
                "note": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"draft": extractive_fallback(query, evidence, note=str(e)), "llm": "fallback", "note": str(e)}
