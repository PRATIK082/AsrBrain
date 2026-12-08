"""Tests for agent tools scaffold."""
from __future__ import annotations

import os
import tempfile

from src.agent.budget import Budget
from src.agent.trace import ToolTrace
from src.agent.tools import spec_lookup, code_search


def test_budget_exhaustion():
    b = Budget(max_steps=1, max_cost=10)
    assert b.can_afford(steps=1)
    b.charge(steps=1)
    assert not b.can_afford(steps=1)
    r = spec_lookup("x", budget=b)
    assert r["status"] == "ABSTAIN"
    assert "budget" in r and r["budget"]["spent_steps"] == 1


def test_spec_lookup_abstains_without_index():
    tr = ToolTrace()
    r = spec_lookup("SWS_X", trace=tr)
    assert r["status"] == "ABSTAIN"
    assert tr.steps() == 1


def test_spec_lookup_with_chunks():
    chunks = [
        {"chunk_id": "c1", "normalized_text": "CanIf_Init implements SWS_CANIF_00072",
         "requirement_ids": ["SWS_CANIF_00072"], "api_names": ["CanIf_Init"]},
    ]
    r = spec_lookup("SWS_CANIF_00072", chunks=chunks, top_k=1)
    assert r["status"] == "ANSWERED"
    assert r["count"] == 1


def test_spec_lookup_with_pipeline():
    class FakePipe:
        def retrieve(self, query, top_k_final=5):
            return {"evidence": [{"chunk_id": "c2", "normalized_text": "x"}]}

    r = spec_lookup("q", pipeline=FakePipe(), top_k=3)
    assert r["count"] == 1
    assert r["status"] == "ANSWERED"


def test_code_search_inline():
    src = "void CanIf_Init(void) {\n  Rte_Read_Speed();\n}\n"
    r = code_search("CanIf_Init", source=src, path="a.c")
    assert r["count"] >= 1
    assert r["matches"][0]["file"] == "a.c"
    assert r["matches"][0]["line"] == 1


def test_code_search_directory(tmp_path):
    d = tmp_path / "code"
    d.mkdir()
    (d / "x.c").write_text("int foo = 1;\n", encoding="utf-8")
    r = code_search("foo", paths=[str(d)])
    assert r["count"] == 1


def test_code_search_budget():
    b = Budget(max_steps=0)
    r = code_search("x", source="x", budget=b)
    assert r["status"] == "ABSTAIN"
    assert "budget" in r


def test_trace_records():
    tr = ToolTrace()
    code_search("foo", source="foo bar", trace=tr)
    spec_lookup("bar", trace=tr)
    assert tr.steps() == 2
    assert tr.to_list()[0]["tool"] == "code_search"


def test_proposal_queue_import():
    from src.security.proposal_queue import ProposalQueue
    q = ProposalQueue()
    p = q.submit("trace_link", {"a": 1})
    assert p.status == "pending"
    q.approve(p.proposal_id, reviewer="alice")
    assert q.get(p.proposal_id).status == "approved"
    assert len(q.list_pending()) == 0
