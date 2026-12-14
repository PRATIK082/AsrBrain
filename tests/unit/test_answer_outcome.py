"""Decision table for the evidence-only answer contract (spec 001, FR-007).

Regression: an unsupported exact token used to force ABSTAIN even when the draft
was properly cited. FR-007 only requires the three-outcome contract
(ANSWERED / PARTIAL / ABSTAIN) with citations and the exact-token guard, so an
unverified token downgrades a grounded draft to PARTIAL and is named as
missing; ABSTAIN stays reserved for drafts with no grounding at all.
"""
from __future__ import annotations

from src.generation.answer import (ABSTAIN, ANSWERED, PARTIAL, contract_outcome,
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
# Exact-token guard: locators are not claims
# ---------------------------------------------------------------------------


def test_line_leading_section_numbers_are_not_exact_tokens():
    report = exact_token_guard(
        "2.8. Watchdog supervision\n1.1.3 Timeout handling\n2.8 Unterminated marker",
        _evidence())
    assert report.unsupported == []


def test_real_number_mid_sentence_is_still_guarded():
    report = exact_token_guard("The limit is 750 ms.", _evidence())
    assert "750 ms" in report.unsupported


def test_file_references_are_not_exact_tokens():
    report = exact_token_guard(
        "Source: pdf\\AUTOSAR_TPS_SystemTemplate.pdf, config\\CanIf_Cfg.arxml, notes.md.",
        _evidence())
    assert report.unsupported == []


# ---------------------------------------------------------------------------
# Contract decision table
# ---------------------------------------------------------------------------


def test_unsupported_token_in_a_cited_draft_is_partial_not_abstain():
    draft = "EthSwitch1 is configured. [E1]"
    verification = {"citation_coverage": 1.0,
                    "verdicts": [{"claim": draft, "evidence_ids": ["c1"]}]}
    outcome, missing = contract_outcome("q", draft, _evidence(), verification, NO_ABSTAIN)
    assert outcome == PARTIAL
    assert any(m.startswith("verbatim evidence for: ") and "EthSwitch1" in m
               for m in missing)


def test_uncited_claim_keeps_its_partial_reason():
    verification = {"citation_coverage": 0.5,
                    "verdicts": [{"claim": "Cited. [E1]", "evidence_ids": ["c1"]},
                                 {"claim": "Uncited sentence.", "evidence_ids": []}]}
    outcome, missing = contract_outcome("q", "Cited. [E1] Uncited sentence.",
                                        _evidence(), verification, NO_ABSTAIN)
    assert outcome == PARTIAL
    assert any(m.startswith("citations for ") for m in missing)


def test_answered_when_cited_and_tokens_are_supported():
    draft = "The watchdog shall be supervised. [E1]"
    outcome, missing = contract_outcome("q", draft, _evidence(), _cited(), NO_ABSTAIN)
    assert (outcome, missing) == (ANSWERED, [])


def test_draft_without_citations_still_abstains():
    verification = {"citation_coverage": 0.0,
                    "verdicts": [{"claim": "The evidence does not cover this.",
                                  "evidence_ids": []}]}
    outcome, missing = contract_outcome("q", "The workspace evidence does not cover "
                                        "this question.", _evidence(), verification,
                                        NO_ABSTAIN)
    assert outcome == ABSTAIN
    assert missing


def test_no_evidence_abstains():
    outcome, _ = contract_outcome("q", "Some draft [E1].", [], _cited(), NO_ABSTAIN)
    assert outcome == ABSTAIN


def test_no_draft_abstains():
    outcome, _ = contract_outcome("q", "   ", _evidence(),
                                  {"citation_coverage": 0.0, "verdicts": []}, NO_ABSTAIN)
    assert outcome == ABSTAIN


def test_low_confidence_abstain_is_respected():
    outcome, _ = contract_outcome("q", "The watchdog shall be supervised. [E1]",
                                  _evidence(), _cited(), {"should_abstain": True})
    assert outcome == ABSTAIN


def test_evidence_contract_names_the_unsupported_token_as_missing():
    out = evidence_contract(
        "How is the switch configured?",
        "The watchdog shall be supervised [E1]. EthSwitch1 is configured.",
        _evidence(), retrieval_score=1.0)
    assert out["outcome"] == PARTIAL
    assert any("EthSwitch1" in m for m in out["missing"])
