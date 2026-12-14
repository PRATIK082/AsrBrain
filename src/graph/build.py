"""Knowledge-graph construction (Phase 4, G2). Deterministic only; inferred edges flagged.

Two builders feed the v3 graph tables (see src/ingestion/migrations.py):

* spec builder — chunk signals (requirement_ids / api_names / ecu_parameters /
  module) become typed nodes; document CONTAINS edges are exact, co-mention edges
  (SATISFIES / REFERENCES / MENTIONS) are inferred and say so. Co-mention is
  same-sentence: two identifiers in one 220-word window may be unrelated, but two
  in one sentence are discussed together.
* ARXML builder — persists what src/ingestion/arxml/graph_export.py already
  computes (CONTAINS / HAS_PORT / REFERENCES_INTERFACE / assembly edges) instead
  of leaving it in process memory.

Node ids are namespaced (``requirement:SWS_X``, ``api:CanIf_Init`` ...), edge ids are
``e-<sha12(src|rel|dst)>`` — same content always yields the same ids, so rebuilds
are idempotent (INSERT OR REPLACE refreshes in place). Non-default workspaces get
their workspace id inserted after the type namespace (``requirement:wsB:SWS_X``),
so identical logical names in two workspaces never share a primary key; the
default workspace keeps the legacy ids. Every row carries the v2 provenance tuple
(snapshot/content-hash/created_by/confidence).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3

from ..config.settings import settings
from ..ingestion.migrations import content_hash

NODE_TYPES = {"document", "module", "requirement", "api", "ecuc",
              "swc", "port", "interface", "runnable", "connector",
              "table", "figure", "artifact",
              # ontology v1 / master prompt section 5
              "standard", "release", "section", "spec_item", "config_param",
              "arxml_element", "signal", "pdu", "source_file", "function",
              "safety_goal", "asil", "test_case", "test_run", "test_result",
              "defect", "baseline",
              # multimodal
              "platform", "chapter", "subsection", "ecuc_parameter", "image",
              "diagram", "equation", "error_code", "state", "event",
              # arxml projection (CamelCase, as emitted by graph_export)
              "ArxmlArtifact", "Composition", "SoftwareComponent", "Port",
              "PortInterface", "Runnable", "EcucParameter", "ArxmlElement",
              "SWC", "Signal", "PDU", "SourceFile", "Function", "Requirement",
              "Module", "API", "ConfigParam", "Document", "Release", "Standard",
              "Section", "SpecItem", "SafetyGoal", "TestCase", "TestRun",
              "TestResult", "Defect", "Baseline", "Artifact", "Connector"}

EDGE_TYPES = {"contains", "references", "satisfies", "CONTAINS", "HAS_PORT",
              "REFERENCES_INTERFACE", "ASSEMBLY_CONNECTS", "DELEGATES_TO",
              # ontology v1
              "part_of", "PART_OF", "defines", "DEFINES", "depends_on",
              "DEPENDS_ON", "configures", "CONFIGURES", "calls", "CALLS",
              "implements", "IMPLEMENTS", "derives_from", "DERIVES_FROM",
              "verified_by", "VERIFIED_BY", "result_of", "RESULT_OF",
              "fails_on", "FAILS_ON", "affects", "AFFECTS", "supersedes",
              "SUPERSEDES", "conflicts_with", "CONFLICTS_WITH",
              # multimodal / existing
              "belongs_to", "available_in", "defined_in", "interacts_with",
              "routes_through", "configured_by", "has_table", "has_image",
              "has_diagram", "explains", "precedes", "transitions_to",
              "differs_from", "supported_by", "co_mentioned", "implements"}
RELATION_TYPES = EDGE_TYPES
RELATIONS = EDGE_TYPES
EDGES = EDGE_TYPES


# ---------------------------------------------------------------------------
# Workspace isolation (spec 001, FR-019; research.md R5)
# ---------------------------------------------------------------------------
# Graph rows carry the workspace in their JSON payload: entities (graph_nodes)
# in ``properties``, relations (graph_edges) in ``provenance``. Rows written
# before workspace scoping existed have no key and belong to the deployment
# default workspace, so predicates stay backward compatible.
def scoped_node_id(kind: str | None, ident: str,
                   workspace_id: str | None = None) -> str:
    """Workspace-qualified graph node id.

    The default workspace keeps the legacy ``kind:ident`` form (and raw ARXML
    ids when ``kind`` is None), so existing stores remain readable. Other
    workspaces get ``kind:<ws>:ident`` (or ``<ws>:<ident>``) so two workspaces can
    hold the same logical name without colliding on the primary key.
    """
    ws = workspace_id or settings.default_workspace
    base = f"{kind}:{ident}" if kind else str(ident)
    if ws == settings.default_workspace:
        return base
    return f"{kind}:{ws}:{ident}" if kind else f"{ws}:{base}"


def entity_workspace_predicate(
        workspace_id: str | None = None) -> tuple[str, tuple[str, ...]]:
    """SQL predicate constraining graph entity (node) queries to one workspace.

    Returns ``(sql, args)``; AND it into every graph_nodes query.
    """
    ws = workspace_id or settings.default_workspace
    return ("COALESCE(json_extract(properties, '$.workspace_id'), ?) = ?",
            (settings.default_workspace, ws))


def relation_workspace_predicate(
        workspace_id: str | None = None) -> tuple[str, tuple[str, ...]]:
    """SQL predicate constraining graph relation (edge) queries to one workspace.

    Returns ``(sql, args)``; AND it into every graph_edges query.
    """
    ws = workspace_id or settings.default_workspace
    return ("COALESCE(json_extract(provenance, '$.workspace_id'), ?) = ?",
            (settings.default_workspace, ws))

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WORDS = re.compile(r"[A-Za-z0-9_]+")
# Requirement-shaped tokens double-filed as api_names by the signal extractor
# (same identifier pattern feeds both lists). They already exist as requirement
# nodes; admitting them as api nodes too fabricates api<->requirement links.
_REQ_SHAPED = re.compile(r"^(SWS|RS|PRS|SRS|TPS|constr)_")
# Truncated identifier fragments ("PRS_E2E_", "ECUC_EthTSyn_") would merge every
# mention into one junk node and corrupt neighborhoods. Text retrieval keeps them;
# the graph does not admit them.
_FRAGMENT = re.compile(r"[_-]$")


def _clean_ids(names: list[str]) -> list[str]:
    return sorted({n for n in (names or []) if n and not _FRAGMENT.search(n)})


def _real_apis(names: list[str]) -> list[str]:
    """Keep only attributable API names: requirement-shaped tokens and bare
    SNAKE_CONSTANTS (E_OK, ANY_IP) are extractor noise, not APIs. module_for_api
    is the established is-this-a-real-API test (prefix must map to a module)."""
    from ..ingestion.metadata import module_for_api
    return sorted({a for a in (names or [])
                   if not _REQ_SHAPED.match(a or "") and module_for_api(a or "")})


def edge_id(src: str, rel: str, dst: str) -> str:
    return "e-" + hashlib.sha256(f"{src}|{rel}|{dst}".encode()).hexdigest()[:12]


def _prov(chunk: dict | None, **extra) -> dict:
    base = {"chunk_id": "", "source_pdf": "", "page": None,
            "release": "", "platform": ""}
    if chunk:
        base.update({"chunk_id": chunk.get("chunk_id", ""),
                     "source_pdf": chunk.get("source_pdf", ""),
                     "page": chunk.get("page_start"),
                     "release": chunk.get("autosar_release", ""),
                     "platform": chunk.get("platform", "")})
    base.update(extra)
    return base


def build_spec(chunks: list[dict], documents: list[dict], snapshot_id: str,
               *, workspace_id: str | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Nodes/edges/trace-links from indexed chunk signals. Pure function (no I/O)."""
    ws = workspace_id or settings.default_workspace
    nodes: dict[str, dict] = {}
    edges: dict[str, dict] = {}
    links: dict[str, dict] = {}

    def add_node(nid, ntype, label, props, conf=1.0):
        nodes.setdefault(nid, {"node_id": nid, "type": ntype, "label": label,
                               "properties": json.dumps({**props, "workspace_id": ws}),
                               "degree": 0,
                               "community": "", "source": props.get("source_pdf", ""),
                               "snapshot_id": snapshot_id,
                               "content_hash": content_hash(nid + label),
                               "created_by": "parser", "confidence": conf})

    def add_edge(src, rel, dst, prov, conf=1.0, inferred=0, method="", weight=1.0):
        eid = edge_id(src, rel, dst)
        edges.setdefault(eid, {"edge_id": eid, "src": src, "dst": dst, "rel": rel,
                               "weight": weight, "confidence": conf,
                               "is_inferred": inferred, "inference_method": method,
                               "provenance": json.dumps({**prov, "workspace_id": ws}),
                               "snapshot_id": snapshot_id,
                               "content_hash": content_hash(src + rel + dst),
                               "created_by": "parser" if not inferred else "parser"})

    def add_link(stype, sid, ttype, tid, ltype, conf, ev, inferred=0):
        lid = f"tr-{ltype}::{sid}::{tid}"
        links.setdefault(lid, {"link_id": lid, "source_type": stype, "source_id": sid,
                               "target_type": ttype, "target_id": tid,
                               "link_type": ltype, "confidence": conf,
                               "evidence": json.dumps(ev), "is_inferred": inferred,
                               "snapshot_id": snapshot_id, "created_by": "parser",
                               "workspace_id": ws})

    for d in documents:
        did = scoped_node_id("document", d['document_id'], ws)
        add_node(did, "document", d.get("title", d["document_id"]),
                 {"source_pdf": d.get("source_pdf", ""),
                  "release": d.get("autosar_release", "")})
    for c in chunks:
        did = scoped_node_id("document", c['document_id'], ws)
        prov = _prov(c)
        if c.get("module"):
            mid = scoped_node_id("module", c["module"], ws)
            add_node(mid, "module", c["module"], {"source_pdf": c.get("source_pdf", "")})
            add_edge(did, "contains", mid, prov)
        reqs = _clean_ids(c.get("requirement_ids", []))
        apis = _clean_ids(_real_apis(c.get("api_names", [])))
        ecucs = _clean_ids(c.get("ecu_parameters", []))
        for r in reqs:
            nid = scoped_node_id("requirement", r, ws)
            add_node(nid, "requirement", r, {"source_pdf": c.get("source_pdf", "")})
            add_edge(did, "contains", nid, prov)
        for a in apis:
            nid = scoped_node_id("api", a, ws)
            add_node(nid, "api", a, {"source_pdf": c.get("source_pdf", "")})
            add_edge(did, "contains", nid, prov)
        for e in ecucs:
            nid = scoped_node_id("ecuc", e, ws)
            add_node(nid, "ecuc", e, {"source_pdf": c.get("source_pdf", "")})
            add_edge(did, "contains", nid, prov)
        # co-mention edges (inferred): identifiers discussed together. Same sentence,
        # not same chunk: a 220-word atomic window can list dozens of unrelated ids
        # (tables especially), but two ids in one sentence are discussed together.
        # Atomic chunks only — merged context unions would explode into noise.
        if c.get("chunk_kind") == "atomic":
            from ..retrieval.reranking import identifier_matches
            text = c.get("normalized_text", "") or ""
            for sent in _SENT_SPLIT.split(text):
                toks = set(_WORDS.findall(sent.lower()))
                if not toks:
                    continue
                sreqs = [r for r in reqs if identifier_matches(toks, r)]
                sapis = [a for a in apis if identifier_matches(toks, a)]
                # List-like sentences (tables, enumerations) name many identifiers
                # without relating them — pairing those is noise, not traceability.
                if len(sreqs) + len(sapis) > 8:
                    continue
                for i in range(len(sreqs)):
                    for j in range(i + 1, len(sreqs)):
                        add_edge(scoped_node_id("requirement", sreqs[i], ws),
                                 "references",
                                 scoped_node_id("requirement", sreqs[j], ws), prov,
                                 conf=0.6, inferred=1, method="same_sentence")
                for a in sapis:
                    for r in sreqs:
                        add_edge(scoped_node_id("api", a, ws), "satisfies",
                                 scoped_node_id("requirement", r, ws), prov,
                                 conf=0.6, inferred=1, method="same_sentence")
                        add_link("api", scoped_node_id("api", a, ws), "requirement",
                                 scoped_node_id("requirement", r, ws),
                                 "satisfies", 0.6, [prov], inferred=1)
    return list(nodes.values()), list(edges.values()), list(links.values())


def build_arxml(topologies: list, snapshot_id: str,
                *, workspace_id: str | None = None) -> tuple[list[dict], list[dict]]:
    """Persist graph_export() projections with snapshot provenance. Pure function."""
    from ..ingestion.arxml.graph_export import export_graph
    ws = workspace_id or settings.default_workspace
    nodes: dict[str, dict] = {}
    edges: dict[str, dict] = {}
    for topo in topologies:
        g = export_graph(topo)
        art = topo.artifact
        for n in g["nodes"]:
            nid = scoped_node_id(None, n["id"], ws)
            nodes.setdefault(nid, {
                "node_id": nid, "type": n.get("type", "artifact"),
                "label": n.get("label", nid),
                "properties": json.dumps({
                    "xpath": n.get("xpath", ""), "artifact_id": art.artifact_id,
                    "source_path": art.source_path,
                    "release": art.autosar_release or "", "workspace_id": ws}),
                "degree": 0, "community": "", "source": art.source_path,
                "snapshot_id": snapshot_id,
                "content_hash": content_hash(nid),
                "created_by": "parser", "confidence": 1.0})
        for e in g["edges"]:
            src = scoped_node_id(None, e["src"], ws)
            dst = scoped_node_id(None, e["dst"], ws)
            eid = edge_id(src, e["rel"], dst)
            edges.setdefault(eid, {
                "edge_id": eid, "src": src, "dst": dst, "rel": e["rel"],
                "weight": 1.0, "confidence": e.get("confidence", 1.0),
                "is_inferred": 1 if e.get("is_inferred") else 0,
                "inference_method": e.get("inference_method", ""),
                "provenance": json.dumps({
                    "artifact_id": art.artifact_id, "source_path": art.source_path,
                    "source_sha256": art.source_sha256,
                    "release": art.autosar_release or "", "workspace_id": ws}),
                "snapshot_id": snapshot_id,
                "content_hash": content_hash(src + e["rel"] + dst),
                "created_by": "parser"})
    return list(nodes.values()), list(edges.values())


def persist(conn: sqlite3.Connection, nodes: list[dict], edges: list[dict],
            links: list[dict], snapshot_id: str,
            *, workspace_id: str | None = None) -> dict:
    """Full rebuild inside one transaction: wipe + insert. Counts returned.

    Deletes and the degree refresh are workspace-scoped, so rebuilding one
    workspace's graph never wipes or skews another's.
    """
    ws = workspace_id or settings.default_workspace
    ent_sql, ent_args = entity_workspace_predicate(ws)
    rel_sql, rel_args = relation_workspace_predicate(ws)
    cur = conn.cursor()
    cur.execute(f"DELETE FROM graph_nodes WHERE snapshot_id != ? AND {ent_sql}",
                (snapshot_id, *ent_args))
    cur.execute(f"DELETE FROM graph_edges WHERE snapshot_id != ? AND {rel_sql}",
                (snapshot_id, *rel_args))
    if "workspace_id" not in {r[1] for r in cur.execute("PRAGMA table_info(trace_links)")}:
        raise RuntimeError(
            "trace_links.workspace_id is missing: run migrate() to schema v11 "
            "before persisting graph rows (workspace-scoped cleanup)")
    # NULL workspace_id is a pre-v11 row and belongs to the deployment default.
    cur.execute("DELETE FROM trace_links WHERE snapshot_id != ? "
                "AND COALESCE(workspace_id, ?) = ?",
                (snapshot_id, settings.default_workspace, ws))
    for n in nodes:
        cur.execute("INSERT OR REPLACE INTO graph_nodes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (n["node_id"], n["type"], n["label"], n["properties"], n["degree"],
                     n["community"], n["source"], n["snapshot_id"], n["content_hash"],
                     n["created_by"], n["confidence"]))
    for e in edges:
        cur.execute("INSERT OR REPLACE INTO graph_edges VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (e["edge_id"], e["src"], e["dst"], e["rel"], e["weight"],
                     e["confidence"], e["is_inferred"], e["inference_method"],
                     e["provenance"], e["snapshot_id"], e["content_hash"],
                     e["created_by"]))
    for t in links:
        cur.execute("INSERT OR REPLACE INTO trace_links(link_id, source_type, source_id, "
                    "target_type, target_id, link_type, confidence, evidence, is_inferred, "
                    "snapshot_id, created_by, workspace_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (t["link_id"], t["source_type"], t["source_id"], t["target_type"],
                     t["target_id"], t["link_type"], t["confidence"], t["evidence"],
                     t["is_inferred"], t["snapshot_id"], t["created_by"],
                     t.get("workspace_id", ws)))
    # degrees from edge counts (undirected), constrained to the same workspace
    cur.execute(f"""UPDATE graph_nodes SET degree =
                   (SELECT COUNT(*) FROM graph_edges
                    WHERE (graph_edges.src = graph_nodes.node_id
                       OR graph_edges.dst = graph_nodes.node_id)
                      AND {rel_sql})
                   WHERE {ent_sql}""", (*rel_args, *ent_args))
    conn.commit()
    return {"nodes": len(nodes), "edges": len(edges), "links": len(links)}

