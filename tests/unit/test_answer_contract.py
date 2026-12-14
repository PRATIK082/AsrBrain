"""Answer-contract regression tests: exact-token guard false positives and outcome mapping.

The guard protects real exact tokens (IDs, API names, enums, numbers, units) but
numbered outline headings and file references are formatting/locators, not
claims. An unverified exact token downgrades an otherwise grounded answer to
PARTIAL with the token named as missing; it must not force a full ABSTAIN.
"""
from src.generation import answer
from src.schema.evidence import exact_token_guard

EVIDENCE = [
    {
        "chunk_id": "c1",
        "source_pdf": "AUTOSAR_TPS_SystemTemplate.pdf",
        "page_start": 42,
        "section_number": "2.8",
        "section_title": "Ethernet cluster",
        "autosar_release": "R24-11",
        "platform": "Foundation",
        "text": ("EthSwtPortMacLayerSubType configures the MAC layer of the switch port. "
                 "EthSwitch1 is the Ethernet switch. The current limit is 12.5 A."),
    }
]


# --- (1) outline headings and file references are not answer tokens ---------------------

def test_numbered_headings_and_file_refs_produce_no_unsupported_tokens():
    draft = (
        "## 2.8. Ethernet cluster\n"
        "1. Configure the port.\n"
        "1.2.3. Detailed step.\n"
        "See pdf\\AUTOSAR_TPS_SystemTemplate.pdf, foo/bar.py and report.md.\n"
        "The current limit is 12.5 A.\n"
    )
    guard = exact_token_guard(draft, EVIDENCE)
    assert guard.unsupported == []
    # Heading numbers and filename stems never became tokens...
    assert "2.8" not in guard.checked
    assert "1.2.3" not in guard.checked
    assert not any("AUTOSAR_TPS_SystemTemplate" in t for t in guard.checked)
    # ...while a real number with its unit is still guarded.
    assert "12.5 A" in guard.checked


def test_real_api_names_are_still_guarded():
    guard = exact_token_guard("EthTrcv1 configures the transceiver.", EVIDENCE)
    assert guard.unsupported == ["EthTrcv1"]


# --- (2) an unsupported token makes the answer PARTIAL, not ABSTAIN ---------------------

def _cited_verification(n: int) -> dict:
    return {
        "citation_coverage": 1.0,
        "verdicts": [{"claim": f"claim {i}", "evidence_ids": ["c1"]} for i in range(n)],
    }


def test_unsupported_token_yields_partial_naming_it():
    draft = ("EthSwtPortMacLayerSubType configures the MAC layer [E1]. "
             "The transceiver EthTrcv1 is referenced by the port [E1].")
    outcome, missing = answer.contract_outcome(
        "How is the Ethernet switch port configured?", draft, EVIDENCE,
        _cited_verification(2), {"should_abstain": False})
    assert outcome == answer.PARTIAL
    assert outcome != answer.ABSTAIN
    assert missing and missing[0].startswith("verbatim evidence for:")
    assert "EthTrcv1" in missing[0]


def test_fully_cited_draft_without_unsupported_tokens_is_answered():
    draft = ("EthSwtPortMacLayerSubType configures the MAC layer [E1]. "
             "The current limit is 12.5 A [E1].")
    outcome, missing = answer.contract_outcome(
        "How is the Ethernet switch port configured?", draft, EVIDENCE,
        _cited_verification(2), {"should_abstain": False})
    assert outcome == answer.ANSWERED
    assert missing == []


# --- (3) an ungrounded draft still ABSTAINs ---------------------------------------------

def test_uncited_ungrounded_draft_abstains():
    out = answer.evidence_contract(
        "What is the maximum torque of the motor controller?",
        "The workspace evidence does not cover this question.", EVIDENCE)
    assert out["outcome"] == answer.ABSTAIN
    assert out["missing"]


def test_unsupported_token_does_not_rescue_an_ungrounded_draft():
    # No cited claim (citation_coverage == 0): ABSTAIN wins over the token downgrade.
    out = answer.evidence_contract(
        "What is the maximum torque of the motor controller?",
        "EthTrcv1 provides the maximum torque value.", EVIDENCE)
    assert out["outcome"] == answer.ABSTAIN
