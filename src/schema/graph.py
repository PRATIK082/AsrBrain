"""Graph ontology v1: nodes, edges and provenance (Part J).

This module is the single source of truth for the *vocabulary* of the knowledge
graph. ``src.graph.build`` consumes the same identifiers when it projects
spec/ARXML data into the v3 graph tables, and ``src.graph.query`` only ever
executes templates named in its allow-list (no free-form Cypher/SQL).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class GraphNode(BaseModel):
    """A typed graph node with the v2 provenance tuple."""

    node_id: str
    type: str
    label: str = ""
    properties: dict[str, Any] = Field(default_factory=dict)
    degree: int = 0
    community: str = ""
    source: str = ""
    snapshot_id: str = ""
    content_hash: str = ""
    created_by: str = "parser"
    confidence: float = 1.0


class GraphEdge(BaseModel):
    subject: str
    predicate: str
    object: str
    source_chunk_id: str = ""
    source_evidence_id: str = ""   # multimodal evidence id (== chunk id for text)
    source_pdf: str = ""
    page: int = 0
    release: str = ""
    confidence: float = 0.8
    is_inferred: bool = False      # inferred edges are never authoritative alone


# ---------------------------------------------------------------------------
# Ontology v1 (master prompt section 5 + multimodal + ARXML projections).
# Stored as lists so membership tests (``"x" in NODES``) and iteration both work;
# the ``*_SET``/``*_TYPES`` aliases keep older callers working.
# ---------------------------------------------------------------------------
NODE_TYPES_LIST = [
    # Core / master prompt ontology
    "standard", "Standard",
    "release", "Release",
    "document", "Document",
    "section", "Section",
    "spec_item", "SpecItem",
    "module", "Module",
    "api", "API",
    "config_param", "ConfigParam",
    "arxml_element", "ArxmlElement",
    "swc", "SWC",
    "port", "Port",
    "runnable", "Runnable",
    "signal", "Signal",
    "pdu", "PDU",
    "source_file", "SourceFile",
    "function", "Function",
    "requirement", "Requirement",
    "safety_goal", "SafetyGoal", "asil", "ASIL",
    "test_case", "TestCase",
    "test_run", "TestRun",
    "test_result", "TestResult",
    "defect", "Defect",
    "baseline", "Baseline",
    # Multimodal graph vocabulary
    "platform", "chapter", "subsection", "ecuc", "ecuc_parameter", "EcucParameter",
    "table", "image", "diagram", "equation", "interface", "error_code", "state", "event",
    "artifact", "Artifact",
    # ARXML projection vocabulary
    "arxml_artifact", "ArxmlArtifact", "composition", "Composition",
    "software_component", "SoftwareComponent", "connector", "Connector",
    "port_interface", "PortInterface", "runnable_entity",
    # Legacy / retrieval aliases
    "ecuc_param",
]

EDGE_TYPES_LIST = [
    # Master prompt ontology (canonical, uppercase form)
    "PART_OF", "DEFINES", "REFERENCES", "DEPENDS_ON", "CONFIGURES", "CALLS",
    "IMPLEMENTS", "DERIVES_FROM", "SATISFIES", "VERIFIED_BY", "RESULT_OF",
    "FAILS_ON", "AFFECTS", "SUPERSEDES", "CONFLICTS_WITH",
    # Lowercase canonical form used by the spec builder
    "part_of", "defines", "references", "depends_on", "configures", "calls",
    "implements", "derives_from", "satisfies", "verified_by", "result_of",
    "fails_on", "affects", "supersedes", "conflicts_with",
    # Existing builder relations
    "contains", "CONTAINS", "belongs_to", "BELONGS_TO", "available_in", "AVAILABLE_IN",
    "defined_in", "DEFINED_IN", "interacts_with", "INTERACTS_WITH", "routes_through",
    "ROUTES_THROUGH", "configured_by", "CONFIGURED_BY", "has_table", "HAS_TABLE",
    "has_image", "HAS_IMAGE", "has_diagram", "HAS_DIAGRAM", "explains", "EXPLAINS",
    "precedes", "PRECEDES", "transitions_to", "TRANSITIONS_TO", "differs_from",
    "DIFFERS_FROM", "supported_by", "SUPPORTED_BY", "co_mentioned", "CO_MENTIONED",
    # ARXML projection relations
    "HAS_PORT", "REFERENCES_INTERFACE", "ASSEMBLY_CONNECTS", "DELEGATES_TO",
    "has_port", "references_interface", "assembly_connects", "delegates_to",
]

NODES = list(dict.fromkeys(NODE_TYPES_LIST))
RELATIONS = list(dict.fromkeys(EDGE_TYPES_LIST))
NODE_TYPES = NODES
EDGE_TYPES = RELATIONS
RELATION_TYPES = RELATIONS
EDGES = RELATIONS
ALLOWED_NODE_TYPES = set(NODES)
ALLOWED_EDGE_TYPES = set(RELATIONS)
NODE_TYPE_SET = ALLOWED_NODE_TYPES
EDGE_TYPE_SET = ALLOWED_EDGE_TYPES
RELATION_TYPE_SET = ALLOWED_EDGE_TYPES


def is_valid_node_type(value: str) -> bool:
    return value in ALLOWED_NODE_TYPES


def is_valid_edge_type(value: str) -> bool:
    return value in ALLOWED_EDGE_TYPES
