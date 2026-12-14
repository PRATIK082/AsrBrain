"""Regression: guard false positives and the FR-007 outcome contract.

A cited answer regressed to ABSTAIN because ``contract_outcome`` treated any
unsupported exact token as a full abstention and because the guard tokenized the
draft's own formatting: section numbering ("2.8.") and source file names
(``pdf\\AUTOSAR_TPS_SystemTemplate.pdf``). FR-007 only requires the
ANSWERED / PARTIAL / ABSTAIN contract with citations and the exact-token guard,
so an unverified token downgrades a grounded draft to PARTIAL and is named in
``missing`` - ABSTAIN stays reserved for drafts with no grounding at all.
"""
from __future__ import annotations

from src.generation.answer import (ABSTAIN, PARTIAL, contract_outcome,
                                   evidence_contract)
from src.schema.evidence import exact_token_guard

NO_ABSTAIN = {"should_abstain": False}


def _evidence() -> list[dict]:
    return [{
        "chunk_id": "c1",
        "document_id": "doc-a",
        "source_pdf": "pdf\\AUTOSAR_TPS_SystemTemplate.pdf",
        "section_number": "2.8",
        "section_title": "Watchdog supervision",
        "autosar_release": "R24-11",
        "text": "The watchdog shall be supervised. The timeout is 500 ms.",
    }]


def _cited(coverage: float = 1.0) -> dict:
    return {"citation_coverage": coverage,
            "verdicts": [{"claim": "A cited claim. [E1]", "evidence_ids": ["c1"]}]}


# ---------------------------------------------------------------------------
# Guard pre-stripping: formatting is not a claim
# ---------------------------------------------------------------------------


def test_section_numbering_is_not_an_exact_token():
    # "2.8." is outline numbering, also when it ends the line; "12.5 A" has no
    # trailing dot and stays a claim.
    report = exact_token_guard(
        "2.8. Watchdog supervision\n2.8.\nDefine the timeout.",
        _evidence())
    assert "2.8" not in report.checked
    assert "2.8" not in report.unsupported


def test_inline_value_at_line_start_is_not_eaten_as_a_marker():
    report = exact_token_guard("12.5 A is the limit.", _evidence())
    assert "12.5 A" in report.checked


def test_pdf_filename_stem_is_not_an_exact_token():
    report = exact_token_guard(
        "See pdf\\AUTOSAR_TPS_SystemTemplate.pdf for details.", _evidence())
    assert not any("AUTOSAR_TPS_SystemTemplate" in t for t in report.checked)


# ---------------------------------------------------------------------------
# Outcome mapping
# ---------------------------------------------------------------------------


def test_cited_draft_with_one_unsupported_token_is_partial_not_abstain():
    draft = "EthSwitch1 is configured. [E1]"
    verification = {"citation_coverage": 1.0,
                    "verdicts": [{"claim": draft, "evidence_ids": ["c1"]}]}
    outcome, missing = contract_outcome("q", draft, _evidence(), verification,
                                        NO_ABSTAIN)
    assert outcome == PARTIAL
    assert outcome != ABSTAIN
    assert any(m.startswith("verbatim evidence for: ") and "EthSwitch1" in m
               for m in missing)


def test_evidence_contract_delegates_to_the_same_outcome():
    out = evidence_contract(
        "How is the switch configured?",
        "The watchdog shall be supervised [E1]. EthSwitch1 is configured.",
        _evidence(), retrieval_score=1.0)
    assert out["outcome"] == PARTIAL
    assert any("EthSwitch1" in m for m in out["missing"])


def test_draft_without_citations_still_abstains():
    verification = {"citation_coverage": 0.0,
                    "verdicts": [{"claim": "The evidence does not cover this.",
                                  "evidence_ids": []}]}
    outcome, missing = contract_outcome(
        "q", "The workspace evidence does not cover this question.",
        _evidence(), verification, NO_ABSTAIN)
    assert outcome == ABSTAIN
    assert missing
