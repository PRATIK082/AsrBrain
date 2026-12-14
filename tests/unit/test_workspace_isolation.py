"""Workspace isolation (spec 001, FR-019): graph ids, trace links, Qdrant defaults."""
import json
import sqlite3

from src.config.settings import settings
from src.graph.build import build_spec, persist, scoped_node_id
from src.graph.query import neighbors, trace_question
from src.ingestion.migrations import (CURRENT_VERSION, get_schema_version,
                                      migrate, rollback)


def _chunk(cid="c1", doc="d1", reqs=None, apis=None):
    reqs = reqs or ["SWS_CANIF_1"]
    apis = apis or ["CanIf_Init"]
    text = f"{' '.join(apis)} implements {' '.join(reqs)} here."
    return {"chunk_id": cid, "document_id": doc, "source_pdf": "f.pdf",
            "page_start": 3, "autosar_release": "4.4.0", "platform": "Classic",
            "module": "", "chunk_kind": "atomic", "normalized_text": text,
            "requirement_ids": reqs, "api_names": apis, "ecu_parameters": []}


def _doc(doc="d1"):
    return {"document_id": doc, "source_pdf": "f.pdf", "title": "SWS_CanIf.pdf",
            "autosar_release": "4.4.0"}


def _graph_db(tmp_path):
    db = str(tmp_path / "graph.db")
    conn = sqlite3.connect(db)
    migrate(conn)
    return conn, db


def _persist(conn, workspace_id, snapshot_id, chunk_id="c1"):
    nodes, edges, links = build_spec([_chunk(cid=chunk_id)], [_doc()],
                                    snapshot_id, workspace_id=workspace_id)
    persist(conn, nodes, edges, links, snapshot_id, workspace_id=workspace_id)
    return nodes, edges, links


def test_default_workspace_ids_stay_backward_compatible():
    assert scoped_node_id("requirement", "SWS_CANIF_1") == "requirement:SWS_CANIF_1"
    assert (scoped_node_id("requirement", "SWS_CANIF_1", settings.default_workspace)
            == "requirement:SWS_CANIF_1")
    assert scoped_node_id("requirement", "SWS_CANIF_1", "wsB") != "requirement:SWS_CANIF_1"


def test_identical_logical_names_do_not_overwrite(tmp_path):
    conn, _ = _graph_db(tmp_path)
    a_nodes, _, _ = _persist(conn, "wsA", "run-a")
    b_nodes, _, _ = _persist(conn, "wsB", "run-b")
    ids_a = {n["node_id"] for n in a_nodes}
    ids_b = {n["node_id"] for n in b_nodes}
    assert ids_a and ids_b and ids_a.isdisjoint(ids_b)
    rows = dict(conn.execute("SELECT node_id, snapshot_id FROM graph_nodes").fetchall())
    assert len(rows) == len(ids_a) + len(ids_b)
    assert all(rows[i] == "run-a" for i in ids_a)
    assert all(rows[i] == "run-b" for i in ids_b)
    conn.close()


def test_rebuilding_b_leaves_a_intact(tmp_path):
    conn, _ = _graph_db(tmp_path)
    _persist(conn, "wsA", "run-a")
    _persist(conn, "wsB", "run-b")
    _persist(conn, "wsB", "run-b2")  # rebuild B
    counts = dict(conn.execute(
        "SELECT snapshot_id, COUNT(*) FROM graph_nodes GROUP BY snapshot_id").fetchall())
    assert counts.get("run-a", 0) > 0      # A untouched
    assert counts.get("run-b", 0) == 0     # B's old rows replaced
    assert counts.get("run-b2", 0) > 0
    a_req = scoped_node_id("requirement", "SWS_CANIF_1", "wsA")
    props = json.loads(conn.execute(
        "SELECT properties FROM graph_nodes WHERE node_id=?", (a_req,)).fetchone()[0])
    assert props["workspace_id"] == "wsA"
    conn.close()


def test_trace_links_cleanup_is_workspace_scoped(tmp_path):
    conn, _ = _graph_db(tmp_path)
    _, _, links_a = _persist(conn, "wsA", "run-a")
    assert links_a  # api satisfies requirement
    _persist(conn, "wsB", "run-b")
    # Pre-v11 row: NULL workspace_id means the deployment default workspace.
    conn.execute(
        "INSERT INTO trace_links(link_id, source_type, source_id, target_type, "
        "target_id, link_type, confidence, evidence, is_inferred, snapshot_id, "
        "created_by) VALUES ('tr-legacy','api','api:Old','requirement',"
        "'requirement:Old','satisfies',1.0,'[]',0,'run-legacy','parser')")
    conn.commit()
    _persist(conn, "wsA", "run-a2")  # rebuild A only

    def count(ws):
        return conn.execute("SELECT COUNT(*) FROM trace_links WHERE workspace_id=?",
                            (ws,)).fetchone()[0]

    assert count("wsA") == 1
    assert count("wsB") == 1  # B's trace link survived A's rebuild
    assert conn.execute("SELECT COUNT(*) FROM trace_links "
                        "WHERE link_id='tr-legacy'").fetchone()[0] == 1
    conn.close()


def test_graph_reads_are_workspace_scoped(tmp_path):
    conn, db = _graph_db(tmp_path)
    _persist(conn, "wsA", "run-a", chunk_id="cA")
    _persist(conn, "wsB", "run-b", chunk_id="cB")
    rid_a = scoped_node_id("requirement", "SWS_CANIF_1", "wsA")
    nb = neighbors(db, rid_a, depth=1, workspace_id="wsA")
    provs = [json.loads(e["provenance"]) for e in nb["edges"]]
    assert provs and {p["chunk_id"] for p in provs} == {"cA"}
    out = trace_question(db, "Which APIs satisfy SWS_CANIF_1?", workspace_id="wsA")
    assert out["chunk_ids"] == ["cA"]
    # unscoped callers land on the default workspace, which has no rows here
    assert trace_question(db, "Which APIs satisfy SWS_CANIF_1?")["chunk_ids"] == []
    conn.close()


def test_qdrant_payload_and_filter_defaults_agree():
    from src.indexing.collections import payload_for
    from src.indexing.qdrant_index import build_workspace_filter
    payload = payload_for({"document_id": "d1"})
    assert payload["workspace_id"] == settings.default_workspace
    assert build_workspace_filter({}) == {"workspace_id": settings.default_workspace}
    # legacy empty payloads normalize to the same default
    assert (payload_for({"workspace_id": ""})["workspace_id"]
            == settings.default_workspace)
    assert build_workspace_filter({"workspace_id": "wsB"}) == {"workspace_id": "wsB"}


def test_trace_links_workspace_migration_is_reversible(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "m.db"))
    assert migrate(conn) == CURRENT_VERSION
    cols = {r[1] for r in conn.execute("PRAGMA table_info(trace_links)")}
    assert "workspace_id" in cols
    assert rollback(conn, target=10) == 10
    cols = {r[1] for r in conn.execute("PRAGMA table_info(trace_links)")}
    assert "workspace_id" not in cols
    assert get_schema_version(conn) == 10
    assert migrate(conn) == CURRENT_VERSION  # re-applies cleanly
    conn.close()
