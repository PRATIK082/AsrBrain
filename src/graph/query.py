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

from ..config.settings import settings
from .build import (entity_workspace_predicate, relation_workspace_predicate,
                    scoped_node_id)


def _node_id(kind: str, ident: str, workspace_id: str | None = None) -> str:
    return scoped_node_id(kind, ident, workspace_id)


def _bare_ident(value: str, kind: str = "",
                workspace_id: str | None = None) -> str:
    """Recover the bare identifier from a (possibly workspace-scoped) node id."""
    ws = workspace_id or settings.default_workspace
    v = str(value or "")
    if kind and v.startswith(kind + ":"):
        v = v[len(kind) + 1:]
    elif not kind and ":" in v:
        _, _, v = v.partition(":")
    if ws != settings.default_workspace and v.startswith(ws + ":"):
        v = v[len(ws) + 1:]
    return v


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
                     rels=params.get("rels"),
                     workspace_id=params.get("workspace_id"))


def _t_evidence_graph(canonical_db: str, **params: Any) -> list[dict]:
    return evidence_graph(canonical_db, params.get("evidence", []) or [],
                         max_ids=int(params.get("max_ids", 6)),
                         workspace_id=params.get("workspace_id"))


def _t_trace_question(canonical_db: str, **params: Any) -> dict:
    return trace_question(canonical_db, params.get("question", params.get("q", "")),
                          workspace_id=params.get("workspace_id"))


def _t_node_lookup(canonical_db: str, **params: Any) -> list[dict]:
    nid = params.get("node_id", params.get("id", ""))
    ent_sql, ent_args = entity_workspace_predicate(params.get("workspace_id"))
    conn = sqlite3.connect(canonical_db)
    try:
        return _rows(conn, f"SELECT * FROM graph_nodes WHERE node_id=? AND {ent_sql}",
                     (nid, *ent_args))
    finally:
        conn.close()


def _t_edges_by_rel(canonical_db: str, **params: Any) -> list[dict]:
    rel = params.get("rel", params.get("relation", ""))
    rel_sql, rel_args = relation_workspace_predicate(params.get("workspace_id"))
    conn = sqlite3.connect(canonical_db)
    try:
        return _rows(conn, f"SELECT * FROM graph_edges WHERE rel=? AND {rel_sql}",
                     (rel, *rel_args))
    finally:
        conn.close()


def _t_nodes_by_type(canonical_db: str, **params: Any) -> list[dict]:
    ntype = params.get("type", params.get("node_type", ""))
    ent_sql, ent_args = entity_workspace_predicate(params.get("workspace_id"))
    conn = sqlite3.connect(canonical_db)
    try:
        return _rows(conn, f"SELECT * FROM graph_nodes WHERE type=? AND {ent_sql}",
                     (ntype, *ent_args))
    finally:
        conn.close()


def _t_list_nodes(canonical_db: str, **params: Any) -> list[dict]:
    ent_sql, ent_args = entity_workspace_predicate(params.get("workspace_id"))
    conn = sqlite3.connect(canonical_db)
    try:
        limit = int(params.get("limit", 100))
        return _rows(conn, f"SELECT * FROM graph_nodes WHERE {ent_sql} LIMIT ?",
                     (*ent_args, limit))
    finally:
        conn.close()


def _t_list_edges(canonical_db: str, **params: Any) -> list[dict]:
    rel_sql, rel_args = relation_workspace_predicate(params.get("workspace_id"))
    conn = sqlite3.connect(canonical_db)
    try:
        limit = int(params.get("limit", 100))
        return _rows(conn, f"SELECT * FROM graph_edges WHERE {rel_sql} LIMIT ?",
                     (*rel_args, limit))
    finally:
        conn.close()


def _t_apis_for_requirement(canonical_db: str, **params: Any) -> dict:
    ws = params.get("workspace_id")
    rid = params.get("requirement_id", params.get("id", ""))
    bare = _bare_ident(rid, "requirement", ws)
    return trace_question(canonical_db, f"Which APIs satisfy {bare}?", workspace_id=ws)


def _t_requirements_for_api(canonical_db: str, **params: Any) -> dict:
    ws = params.get("workspace_id")
    aid = params.get("api", params.get("api_name", params.get("id", "")))
    bare = _bare_ident(aid, "api", ws)
    return trace_question(canonical_db, f"Which requirements does {bare} satisfy?",
                          workspace_id=ws)


def _t_requirements_referenced(canonical_db: str, **params: Any) -> dict:
    ws = params.get("workspace_id")
    rid = params.get("requirement_id", params.get("id", ""))
    bare = _bare_ident(rid, "requirement", ws)
    return trace_question(canonical_db, f"Which requirements does {bare} reference?",
                          workspace_id=ws)


def _t_neighborhood(canonical_db: str, **params: Any) -> dict:
    ws = params.get("workspace_id")
    nid = params.get("node_id", params.get("id", ""))
    return trace_question(canonical_db, f"What connects to {_bare_ident(nid, '', ws)}?",
                          workspace_id=ws)


_ENT_WS = "COALESCE(json_extract(properties, '$.workspace_id'), ?) = ?"
_REL_WS = "COALESCE(json_extract(provenance, '$.workspace_id'), ?) = ?"

SQL_NEIGHBORS = f"SELECT * FROM graph_edges WHERE (src=? OR dst=?) AND {_REL_WS}"
SQL_NODE_LOOKUP = f"SELECT * FROM graph_nodes WHERE node_id=? AND {_ENT_WS}"
SQL_EDGES_BY_REL = f"SELECT * FROM graph_edges WHERE rel=? AND {_REL_WS}"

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
    "nodes_by_type": f"SELECT * FROM graph_nodes WHERE type=? AND {_ENT_WS}",
    "list_nodes": f"SELECT * FROM graph_nodes WHERE {_ENT_WS} LIMIT ?",
    "list_edges": f"SELECT * FROM graph_edges WHERE {_REL_WS} LIMIT ?",
    "evidence_graph": f"SELECT * FROM graph_edges WHERE src IN (?) AND {_REL_WS}",
    "trace_question": f"SELECT * FROM graph_edges WHERE (src=? OR dst=?) AND {_REL_WS}",
    "apis_for_requirement": f"SELECT * FROM graph_edges WHERE dst=? AND rel='satisfies' AND {_REL_WS}",
    "requirements_for_api": f"SELECT * FROM graph_edges WHERE src=? AND rel='satisfies' AND {_REL_WS}",
    "requirements_referenced": f"SELECT * FROM graph_edges WHERE src=? AND rel='references' AND {_REL_WS}",
    "neighborhood": f"SELECT * FROM graph_edges WHERE (src=? OR dst=?) AND {_REL_WS}",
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
              rels: list[str] | None = None,
              workspace_id: str | None = None) -> dict:
    """Breadth-first neighborhood with provenance; optionally restricted to rels."""
    conn = sqlite3.connect(canonical_db)
    conn.row_factory = sqlite3.Row
    rel_sql, rel_args = relation_workspace_predicate(workspace_id)
    ent_sql, ent_args = entity_workspace_predicate(workspace_id)
    seen = {node_id}
    frontier = {node_id}
    out_edges: list[dict] = []
    for _ in range(max(1, depth)):
        nxt: set[str] = set()
        if frontier:
            q = ("SELECT * FROM graph_edges WHERE (src IN (%s) OR dst IN (%s)) AND %s" % (
                ",".join("?" * len(frontier)), ",".join("?" * len(frontier)), rel_sql))
            args: list = list(frontier) + list(frontier) + list(rel_args)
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
        "SELECT * FROM graph_nodes WHERE node_id IN (%s) AND %s"
        % (",".join("?" * len(seen)), ent_sql),
        list(seen) + list(ent_args))]
    conn.close()
    return {"node_id": node_id, "nodes": nodes, "edges": out_edges}


def evidence_graph(canonical_db: str, evidence: list[dict],
                   max_ids: int = 6,
                   workspace_id: str | None = None) -> list[dict]:
    """Edges for the UI Graph tab, read from the persistent store (not ephemeral).

    Collects requirement/API/ECUC identifiers from the answer's evidence, returns
    their depth-1 neighborhoods as render dicts (subject/object/predicate/source).
    Bounded: at most ``max_ids`` identifiers, 30 edges. Empty store -> [].
    """
    ent_sql, ent_args = entity_workspace_predicate(workspace_id)
    wanted: list[str] = []
    for c in evidence or []:
        for rid in (c.get("requirement_ids", []) or [])[:3]:
            wanted.append(_node_id("requirement", rid, workspace_id))
        for aid in (c.get("api_names", []) or [])[:3]:
            wanted.append(_node_id("api", aid, workspace_id))
        for eid in (c.get("ecu_parameters", []) or [])[:2]:
            wanted.append(_node_id("ecuc", eid, workspace_id))
    seen: set[str] = set()
    ids = [i for i in wanted if not (i in seen or seen.add(i))][:max_ids]
    if not ids:
        return []
    try:
        conn = sqlite3.connect(canonical_db)
        conn.row_factory = sqlite3.Row
        labels = {r["node_id"]: r["label"] for r in conn.execute(
            "SELECT node_id, label FROM graph_nodes WHERE node_id IN (%s) AND %s"
            % (",".join("?" * len(ids)), ent_sql), [*ids, *ent_args])}
        conn.close()
    except Exception:
        return []
    out: list[dict] = []
    for nid in ids:
        try:
            nb = neighbors(canonical_db, nid, depth=1, workspace_id=workspace_id)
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
            for r in conn.execute(
                    "SELECT node_id, label FROM graph_nodes WHERE node_id IN (%s) AND %s"
                    % (",".join("?" * len(eps)), ent_sql), [*eps, *ent_args]):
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


def _node_exists(conn: sqlite3.Connection, nid: str,
                 workspace_id: str | None = None) -> bool:
    ent_sql, ent_args = entity_workspace_predicate(workspace_id)
    return conn.execute(f"SELECT 1 FROM graph_nodes WHERE node_id=? AND {ent_sql}",
                        (nid, *ent_args)).fetchone() is not None


def trace_question(canonical_db: str, question: str,
                   workspace_id: str | None = None) -> dict:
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
    rel_sql, rel_args = relation_workspace_predicate(workspace_id)
    ent_sql, ent_args = entity_workspace_predicate(workspace_id)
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
        aid = _node_id("api", _bare_ident(m_api_satisfies.group(1), "api", workspace_id),
                       workspace_id)
        edge_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM graph_edges WHERE src=? AND rel='satisfies' AND {rel_sql}",
            (aid, *rel_args))]
        out["node_ids"] = sorted({aid} | {r["dst"] for r in edge_rows})
    elif m_ref_out:
        rid = _node_id("requirement",
                       _bare_ident(m_ref_out.group(1), "requirement", workspace_id),
                       workspace_id)
        edge_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM graph_edges WHERE src=? AND rel='references' AND {rel_sql}",
            (rid, *rel_args))]
        out["node_ids"] = sorted({rid} | {r["dst"] for r in edge_rows})
    elif inbound_reference_intent and m_ref_in:
        rid = _node_id("requirement",
                       _bare_ident(m_ref_in.group(1), "requirement", workspace_id),
                       workspace_id)
        edge_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM graph_edges WHERE dst=? AND rel='references' AND {rel_sql}",
            (rid, *rel_args))]
        out["node_ids"] = sorted({rid} | {r["src"] for r in edge_rows})
    elif (m_satisfy_req and not m_api_satisfies and
          ("satisf" in ql or "implement" in ql)):
        rid = _node_id("requirement",
                       _bare_ident(m_satisfy_req.group(1), "requirement", workspace_id),
                       workspace_id)
        edge_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM graph_edges WHERE dst=? AND rel='satisfies' AND {rel_sql}",
            (rid, *rel_args))]
        out["node_ids"] = sorted({rid} | {r["src"] for r in edge_rows})
    elif m_connects:
        ident = m_connects.group(1)
        cand = [_node_id(k, ident, workspace_id)
                for k in ("api", "requirement", "module", "ecuc", "ecuc_param")]
        hit = conn.execute(
            "SELECT node_id FROM graph_nodes WHERE node_id IN (%s) AND %s"
            % (",".join("?" * len(cand)), ent_sql), [*cand, *ent_args]).fetchone()
        conn.close()
        if hit:
            nb = neighbors(canonical_db, hit["node_id"], depth=1,
                           workspace_id=workspace_id)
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
        cand = [_node_id(k, ident, workspace_id)
                for k in ("api", "requirement", "module", "ecuc")]
        hit = conn.execute(
            "SELECT node_id FROM graph_nodes WHERE node_id IN (%s) AND %s"
            % (",".join("?" * len(cand)), ent_sql), [*cand, *ent_args]).fetchone()
        conn.close()
        if hit:
            nb = neighbors(canonical_db, hit["node_id"], depth=1,
                           workspace_id=workspace_id)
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
