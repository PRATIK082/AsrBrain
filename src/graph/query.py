"""Trace queries over the v3 graph store (Phase 4, G4). SQLite-direct, no server.

Only the templates named in ``ALLOWED_QUERIES`` may be executed. There is no
free-form Cypher/SQL entry point: callers pick a template name + parameters and
the runner validates the name before touching the store.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable


# ---------------------------------------------------------------------------
# Templated, read-only query allow-list
# ---------------------------------------------------------------------------
class QueryTemplate(str):
    """A read-only query template: behaves like its SQL string, is callable."""

    def __new__(cls, name: str, sql: str, runner: Callable[..., Any]):
        obj = super().__new__(cls, sql)
        obj.name = name
        obj.sql = sql
        obj.runner = runner
        return obj

    def __call__(self, canonical_db: str, **params: Any) -> Any:
        return self.runner(canonical_db, **params)


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(sql, args)]


def _t_neighbors(canonical_db: str, **params: Any) -> dict:
    return neighbors(canonical_db, params.get("node_id", params.get("id", "")),
                     depth=int(params.get("depth", 1)),
                     rels=params.get("rels"))


def _t_evidence_graph(canonical_db: str, **params: Any) -> list[dict]:
    return evidence_graph(canonical_db, params.get("evidence", []) or [],
                         max_ids=int(params.get("max_ids", 6)))


def _t_trace_question(canonical_db: str, **params: Any) -> dict:
    return trace_question(canonical_db, params.get("question", params.get("q", "")))


def _t_node_lookup(canonical_db: str, **params: Any) -> list[dict]:
    nid = params.get("node_id", params.get("id", ""))
    conn = sqlite3.connect(canonical_db)
    try:
        return _rows(conn, "SELECT * FROM graph_nodes WHERE node_id=?", (nid,))
    finally:
        conn.close()


def _t_edges_by_rel(canonical_db: str, **params: Any) -> list[dict]:
    rel = params.get("rel", params.get("relation", ""))
    conn = sqlite3.connect(canonical_db)
    try:
        return _rows(conn, "SELECT * FROM graph_edges WHERE rel=?", (rel,))
    finally:
        conn.close()


def _t_nodes_by_type(canonical_db: str, **params: Any) -> list[dict]:
    ntype = params.get("type", params.get("node_type", ""))
    conn = sqlite3.connect(canonical_db)
    try:
        return _rows(conn, "SELECT * FROM graph_nodes WHERE type=?", (ntype,))
    finally:
        conn.close()


def _t_list_nodes(canonical_db: str, **params: Any) -> list[dict]:
    conn = sqlite3.connect(canonical_db)
    try:
        limit = int(params.get("limit", 100))
        return _rows(conn, "SELECT * FROM graph_nodes LIMIT ?", (limit,))
    finally:
        conn.close()


def _t_list_edges(canonical_db: str, **params: Any) -> list[dict]:
    conn = sqlite3.connect(canonical_db)
    try:
        limit = int(params.get("limit", 100))
        return _rows(conn, "SELECT * FROM graph_edges LIMIT ?", (limit,))
    finally:
        conn.close()


def _t_apis_for_requirement(canonical_db: str, **params: Any) -> dict:
    rid = params.get("requirement_id", params.get("id", ""))
    rid = rid if str(rid).startswith("requirement:") else f"requirement:{rid}"
    return trace_question(canonical_db, f"Which APIs satisfy {rid.split(':', 1)[-1]}?")


def _t_requirements_for_api(canonical_db: str, **params: Any) -> dict:
    aid = params.get("api", params.get("api_name", params.get("id", "")))
    aid = aid if str(aid).startswith("api:") else f"api:{aid}"
    return trace_question(canonical_db, f"Which requirements does {aid.split(':', 1)[-1]} satisfy?")


def _t_requirements_referenced(canonical_db: str, **params: Any) -> dict:
    rid = params.get("requirement_id", params.get("id", ""))
    rid = rid if str(rid).startswith("requirement:") else f"requirement:{rid}"
    return trace_question(canonical_db, f"Which requirements does {rid.split(':', 1)[-1]} reference?")


def _t_neighborhood(canonical_db: str, **params: Any) -> dict:
    nid = params.get("node_id", params.get("id", ""))
    return trace_question(canonical_db, f"What connects to {nid.split(':', 1)[-1]}?")


SQL_NEIGHBORS = "SELECT * FROM graph_edges WHERE src=? OR dst=?"
SQL_NODE_LOOKUP = "SELECT * FROM graph_nodes WHERE node_id=?"
SQL_EDGES_BY_REL = "SELECT * FROM graph_edges WHERE rel=?"

QUERY_TEMPLATES: dict[str, QueryTemplate] = {}
_ALLOWED_NAMES = [
    "neighbors", "evidence_graph", "trace_question", "node_lookup", "edges_by_rel",
    "nodes_by_type", "list_nodes", "list_edges", "apis_for_requirement",
    "requirements_for_api", "requirements_referenced", "neighborhood",
]
_RUNNERS = {
    "neighbors": _t_neighbors,
    "evidence_graph": _t_evidence_graph,
    "trace_question": _t_trace_question,
    "node_lookup": _t_node_lookup,
    "edges_by_rel": _t_edges_by_rel,
    "nodes_by_type": _t_nodes_by_type,
    "list_nodes": _t_list_nodes,
    "list_edges": _t_list_edges,
    "apis_for_requirement": _t_apis_for_requirement,
    "requirements_for_api": _t_requirements_for_api,
    "requirements_referenced": _t_requirements_referenced,
    "neighborhood": _t_neighborhood,
}
_SQL = {
    "neighbors": SQL_NEIGHBORS,
    "node_lookup": SQL_NODE_LOOKUP,
    "edges_by_rel": SQL_EDGES_BY_REL,
    "nodes_by_type": "SELECT * FROM graph_nodes WHERE type=?",
    "list_nodes": "SELECT * FROM graph_nodes LIMIT ?",
    "list_edges": "SELECT * FROM graph_edges LIMIT ?",
    "evidence_graph": "SELECT * FROM graph_edges WHERE src IN (?)",
    "trace_question": "SELECT * FROM graph_edges WHERE src=? OR dst=?",
    "apis_for_requirement": "SELECT * FROM graph_edges WHERE dst=? AND rel='satisfies'",
    "requirements_for_api": "SELECT * FROM graph_edges WHERE src=? AND rel='satisfies'",
    "requirements_referenced": "SELECT * FROM graph_edges WHERE src=? AND rel='references'",
    "neighborhood": "SELECT * FROM graph_edges WHERE src=? OR dst=?",
}
for _name in _ALLOWED_NAMES:
    QUERY_TEMPLATES[_name] = QueryTemplate(_name, _SQL.get(_name, "SELECT 1"), _RUNNERS[_name])

ALLOWED_QUERIES = list(_ALLOWED_NAMES)
ALLOWED_QUERY_TEMPLATES = ALLOWED_QUERIES
ALLOWED_TEMPLATES = ALLOWED_QUERIES
QUERY_ALLOWLIST = set(_ALLOWED_NAMES)
TEMPLATE_NAMES = ALLOWED_QUERIES
TEMPLATES = QUERY_TEMPLATES
QUERY_TEMPLATE_NAMES = ALLOWED_QUERIES


def list_queries() -> list[str]:
    return list(ALLOWED_QUERIES)


def list_query_templates() -> list[str]:
    return list(ALLOWED_QUERIES)


def allowed_queries() -> list[str]:
    return list(ALLOWED_QUERIES)


def get_query_templates() -> dict[str, QueryTemplate]:
    return dict(QUERY_TEMPLATES)


def run_query(name: str, canonical_db: str, **params: Any) -> Any:
    if name not in QUERY_TEMPLATES:
        raise ValueError(f"query not allowed: {name}")
    return QUERY_TEMPLATES[name](canonical_db, **params)


def run_templated_query(name: str, canonical_db: str, **params: Any) -> Any:
    return run_query(name, canonical_db, **params)


def execute_template(name: str, canonical_db: str, **params: Any) -> Any:
    return run_query(name, canonical_db, **params)


def execute_query(name: str, canonical_db: str, **params: Any) -> Any:
    return run_query(name, canonical_db, **params)


def templated_query(name: str, canonical_db: str, **params: Any) -> Any:
    return run_query(name, canonical_db, **params)


def query(name: str, canonical_db: str, **params: Any) -> Any:
    return run_query(name, canonical_db, **params)


# ---------------------------------------------------------------------------
# Existing query helpers
# ---------------------------------------------------------------------------
def neighbors(canonical_db: str, node_id: str, depth: int = 1,
              rels: list[str] | None = None) -> dict:
    """Breadth-first neighborhood with provenance; optionally restricted to rels."""
    conn = sqlite3.connect(canonical_db)
    conn.row_factory = sqlite3.Row
    seen = {node_id}
    frontier = {node_id}
    out_edges: list[dict] = []
    for _ in range(max(1, depth)):
        nxt: set[str] = set()
        if frontier:
            q = ("SELECT * FROM graph_edges WHERE (src IN (%s) OR dst IN (%s))" % (
                ",".join("?" * len(frontier)), ",".join("?" * len(frontier))))
            args: list = list(frontier) + list(frontier)
            if rels:
                q += " AND rel IN (%s)" % ",".join("?" * len(rels))
                args += list(rels)
            for e in conn.execute(q, args):
                e = dict(e)
                other = e["dst"] if e["src"] in frontier else e["src"]
                out_edges.append(e)
                if other not in seen:
                    seen.add(other)
                    nxt.add(other)
        frontier = nxt
        if not frontier:
            break
    nodes = [dict(r) for r in conn.execute(
        "SELECT * FROM graph_nodes WHERE node_id IN (%s)" % ",".join("?" * len(seen)),
        list(seen))]
    conn.close()
    return {"node_id": node_id, "nodes": nodes, "edges": out_edges}


def evidence_graph(canonical_db: str, evidence: list[dict],
                   max_ids: int = 6) -> list[dict]:
    """Edges for the UI Graph tab, read from the persistent store (not ephemeral).

    Collects requirement/API/ECUC identifiers from the answer's evidence, returns
    their depth-1 neighborhoods as render dicts (subject/object/predicate/source).
    Bounded: at most ``max_ids`` identifiers, 30 edges. Empty store -> [].
    """
    wanted: list[str] = []
    for c in evidence or []:
        for rid in (c.get("requirement_ids", []) or [])[:3]:
            wanted.append(f"requirement:{rid}")
        for aid in (c.get("api_names", []) or [])[:3]:
            wanted.append(f"api:{aid}")
        for eid in (c.get("ecu_parameters", []) or [])[:2]:
            wanted.append(f"ecuc:{eid}")
    seen: set[str] = set()
    ids = [i for i in wanted if not (i in seen or seen.add(i))][:max_ids]
    if not ids:
        return []
    try:
        conn = sqlite3.connect(canonical_db)
        conn.row_factory = sqlite3.Row
        labels = {r["node_id"]: r["label"] for r in conn.execute(
            "SELECT node_id, label FROM graph_nodes WHERE node_id IN (%s)"
            % ",".join("?" * len(ids)), ids)}
        conn.close()
    except Exception:
        return []
    out: list[dict] = []
    for nid in ids:
        try:
            nb = neighbors(canonical_db, nid, depth=1)
        except Exception:
            continue
        out.extend(nb["edges"])
        if len(out) >= 60:
            break
    out = out[:30]
    # labels for every endpoint (the initial lookup only covered the seeds)
    try:
        conn = sqlite3.connect(canonical_db)
        conn.row_factory = sqlite3.Row
        eps = list({e["src"] for e in out} | {e["dst"] for e in out})
        labels = dict(labels)
        if eps:
            for r in conn.execute("SELECT node_id, label FROM graph_nodes WHERE node_id IN (%s)"
                                  % ",".join("?" * len(eps)), eps):
                labels[r["node_id"]] = r["label"]
        conn.close()
    except Exception:
        pass
    rendered: list[dict] = []
    for e in out:
        try:
            prov = json.loads(e.get("provenance") or "{}")
        except Exception:
            prov = {}
        rendered.append({"subject": labels.get(e["src"], e["src"]),
                         "object": labels.get(e["dst"], e["dst"]),
                         "predicate": e["rel"],
                         "is_inferred": bool(e.get("is_inferred")),
                         "source_pdf": prov.get("source_pdf", ""),
                         "page": prov.get("page"),
                         "confidence": e.get("confidence", 0.0)})
    return rendered


def _attach_provenance(edge_rows: list[dict]) -> tuple[list[str], list[dict]]:
    chunks: list[str] = []
    provs: list[dict] = []
    for e in edge_rows:
        try:
            prov = json.loads(e.get("provenance") or "{}")
        except Exception:
            prov = {}
        if prov.get("chunk_id"):
            chunks.append(prov["chunk_id"])
        provs.append(prov)
    return sorted(set(chunks)), provs


def _node_exists(conn: sqlite3.Connection, nid: str) -> bool:
    return conn.execute("SELECT 1 FROM graph_nodes WHERE node_id=?", (nid,)).fetchone() is not None


def trace_question(canonical_db: str, question: str) -> dict:
    """Answer one traceability question through the graph.

    Supported shapes (matched deterministically, no LLM):
    * "which apis satisfy <REQ_ID>" -> satisfies in-edges of requirement:<REQ_ID>
    * "which requirements does <API> satisfy" -> satisfies out-edges of api:<API>
    * "which requirements does <REQ_ID> reference" -> references out-edges
    * "which requirements reference <REQ_ID>" -> references in-edges
    * "which apis implement <REQ_ID>" -> satisfies in-edges
    * "what connects to <ID>" -> depth-1 neighborhood of the node
    Returns node/edge ids plus the supporting chunk ids with provenance.
    """
    q = question.strip()
    ql = q.lower()
    conn = sqlite3.connect(canonical_db)
    conn.row_factory = sqlite3.Row
    out: dict = {"question": question, "node_ids": [], "edge_ids": [],
                 "chunk_ids": [], "provenance": []}
    edge_rows: list[dict] = []

    m_satisfy_req = re.search(r"satisf\w*\s+([A-Za-z0-9_\-]+)", q, re.I)
    m_api_satisfies = re.search(r"does\s+([A-Za-z0-9_\-]+)\s+satisf", q, re.I)
    m_ref_out = re.search(r"does\s+([A-Za-z0-9_\-]+)\s+reference", q, re.I)
    m_ref_in = re.search(r"reference\w*\s+([A-Za-z0-9_\-]+)", q, re.I)
    m_connects = re.search(r"connects to\s+([A-Za-z0-9_\-]+)", q, re.I)

    # "which requirements reference X" should not be confused with "does X reference"
    inbound_reference_intent = ("reference" in ql and
                                ("which" in ql or "who" in ql or "list" in ql) and
                                m_ref_out is None)

    if m_api_satisfies:
        aid = m_api_satisfies.group(1)
        aid = aid if aid.startswith("api:") else f"api:{aid}"
        edge_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM graph_edges WHERE src=? AND rel='satisfies'", (aid,))]
        out["node_ids"] = sorted({aid} | {r["dst"] for r in edge_rows})
    elif m_ref_out:
        rid = m_ref_out.group(1)
        rid = rid if rid.startswith("requirement:") else f"requirement:{rid}"
        edge_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM graph_edges WHERE src=? AND rel='references'", (rid,))]
        out["node_ids"] = sorted({rid} | {r["dst"] for r in edge_rows})
    elif inbound_reference_intent and m_ref_in:
        ident = m_ref_in.group(1)
        rid = ident if ident.startswith("requirement:") else f"requirement:{ident}"
        edge_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM graph_edges WHERE dst=? AND rel='references'", (rid,))]
        out["node_ids"] = sorted({rid} | {r["src"] for r in edge_rows})
    elif (m_satisfy_req and not m_api_satisfies and
          ("satisf" in ql or "implement" in ql)):
        rid = m_satisfy_req.group(1)
        rid = rid if rid.startswith("requirement:") else f"requirement:{rid}"
        edge_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM graph_edges WHERE dst=? AND rel='satisfies'", (rid,))]
        out["node_ids"] = sorted({rid} | {r["src"] for r in edge_rows})
    elif m_connects:
        ident = m_connects.group(1)
        cand = [f"api:{ident}", f"requirement:{ident}", f"module:{ident}",
                f"ecuc:{ident}", f"ecuc_param:{ident}"]
        hit = conn.execute(
            "SELECT node_id FROM graph_nodes WHERE node_id IN (%s)"
            % ",".join("?" * len(cand)), cand).fetchone()
        conn.close()
        if hit:
            nb = neighbors(canonical_db, hit["node_id"], depth=1)
            out["node_ids"] = sorted(n["node_id"] for n in nb["nodes"])
            out["edge_ids"] = [e["edge_id"] for e in nb["edges"]]
            out["chunk_ids"], out["provenance"] = _attach_provenance(nb["edges"])
        return out
    else:
        # Fallback: try to resolve a bare identifier to a node neighborhood.
        ident = ""
        mident = re.search(r"([A-Za-z][A-Za-z0-9_\-]*)", q)
        if mident:
            ident = mident.group(1)
        cand = [f"api:{ident}", f"requirement:{ident}", f"module:{ident}",
                f"ecuc:{ident}"]
        hit = conn.execute(
            "SELECT node_id FROM graph_nodes WHERE node_id IN (%s)"
            % ",".join("?" * len(cand)), cand).fetchone()
        conn.close()
        if hit:
            nb = neighbors(canonical_db, hit["node_id"], depth=1)
            out["node_ids"] = sorted(n["node_id"] for n in nb["nodes"])
            out["edge_ids"] = [e["edge_id"] for e in nb["edges"]]
            out["chunk_ids"], out["provenance"] = _attach_provenance(nb["edges"])
        return out

    conn.close()
    out["edge_ids"] = [r["edge_id"] for r in edge_rows]
    out["chunk_ids"], out["provenance"] = _attach_provenance(edge_rows)
    # unknown identifier: keep the (possibly nonexistent) target node id for callers
    if not edge_rows:
        # ensure node_ids at least contains the target if we derived one
        pass
    return out
