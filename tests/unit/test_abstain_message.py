"""The abstain message names the real gap: retrieval slots vs grounding."""
from src.generation.verification import abstain_message

EV = [{"source_pdf": "pdf\\AUTOSAR_TPS_SystemTemplate.pdf", "page_start": 1618}]


def test_no_evidence_names_retrieval_slots():
    msg = abstain_message("q", {"releases": [], "modules": ["Eth"]}, [])
    assert "- releases: []" in msg
    assert "- modules: ['Eth']" in msg
    assert "citations for the drafted answer" not in msg


def test_evidence_retrieved_names_grounding_gap():
    msg = abstain_message("q", {"releases": [], "modules": ["Eth"]}, EV)
    assert "citations for the drafted answer" in msg
    assert "- releases:" not in msg
    assert "p.1618" in msg


def test_cut_off_adds_token_cap_hint():
    assert "response-length cap" in abstain_message("q", {}, EV, cut_off=True)
    assert "response-length cap" not in abstain_message("q", {}, EV)


def test_prefix_stable_for_outcome_classification():
    # src/chat/store.py classifies ABSTAIN by this prefix.
    assert abstain_message("q", {}, EV).startswith(
        "I could not verify this answer from the indexed AUTOSAR")
