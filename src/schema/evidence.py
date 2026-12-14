"""Shared evidence contract for retrieval, API, and UI (Slice 2).

Also hosts the exact-token guard (spec 001, T028; constitution Principle I): every
ID, API name, enum value, number and unit in an answer must appear verbatim in the
cited evidence. The token set is defined once, in the evaluation harness
(``src/evaluation/metrics.py``), so the guard and the hallucinated-identifier
metric can never drift apart.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field, asdict

# Reused, not re-declared: these are the exact-token patterns the golden-set
# metrics already protect (requirement/API identifiers, CamelCase names,
# numbers with units).
from ..evaluation.metrics import (
    API_NAME_RE,
    CAMEL_RE,
    NUMBER_UNIT_RE,
    REQ_ID_RE,
    extract_exact_tokens,
)

#: Non-claim fragments removed before token extraction.
_CITATION_RE = re.compile(r"\[E\d+\]")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
#: Units recognised by NUMBER_UNIT_RE, so a line-leading value with a unit
#: ("12.5 A is the limit") is not mistaken for section numbering.
_UNIT_WORDS = r"(?:ms|us|ns|s|mm|Hz|kHz|MHz|GB|MB|KB|kB|bit|bytes?|mA|A|V|W|%)"
#: Numbered outline markers / section headings at line start ("1.", "2.8.",
#: "1.2.3") plus the bullet markers -, *, +. Anchored to line starts, so a real
#: number mid-sentence stays a claim. A dotted number is a marker when it is
#: terminated ("2.8.", "2.8)", possibly at end of line) or has several
#: components ("1.1.3"); a line-leading value followed by a unit ("12.5 A")
#: stays a claim.
_LIST_MARKER_RE = re.compile(
    rf"^\s*(?:\d+(?:\.\d+)*(?:[.)](?=\s|$)|(?=\s+(?!{_UNIT_WORDS}\b)))|[-*+](?=\s|$))",
    re.M)
#: File references (paths/filenames with a known extension): pdf\X.pdf,
#: foo/bar.py, report.md. Their stems are locators, not answer tokens.
_FILE_EXT_RE = (r"(?:markdown|jsonl|arxml|json|toml|yaml|yml|pdf|md|txt|rst|py|xml|xsd|xsl|"
                r"ini|cfg|html?|css|sqlite|sql|csv|tsv|jsx|tsx|js|ts|cc|cpp|hpp|c|h|cs|java|"
                r"sh|bat|ps1|dot|puml|mmd|svg|png|jpe?g|gif|zip|log|onnx|dtd|db)")
_FILE_REF_RE = re.compile(rf"(?<![\w])[\w./\\-]*[\w-]\.{_FILE_EXT_RE}\b", re.I)
_PAGE_REF_RE = re.compile(r"\b(?:p|pp|page|pages)\.?\s*\d+(?:\s*[-\u2013]\s*\d+)?", re.I)
#: ALL_CAPS constants / enum values, e.g. E_OK, STD_ON, CANIF_DEV_ERROR_DETECT.
_ENUM_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
#: Generic hyphenated identifiers the underscore patterns miss: MTR-001,
#: DTC-U0100, CAN-A, ISO-26262.
_HYPHEN_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)+\b")
#: Version / section labels, e.g. 4.4, 4.4.0, 8.3.1.
_VERSION_RE = re.compile(r"\b\d+\.\d+(?:\.\d+)*\b")
#: Bare numbers (not part of a dotted version, identifier or file name).
_BARE_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w.])")
_WS_RE = re.compile(r"\s+")

#: Text fields of an evidence item that count as citable content.
_TEXT_FIELDS = ("text", "normalized_text", "compressed", "compressed_text",
                "section_number", "section_title", "source_pdf",
                "autosar_release", "platform", "module", "printed_page_number")
#: Identifier fields extracted from the chunk text by the ingestion pipeline.
_LIST_FIELDS = ("requirement_ids", "api_names", "ecu_parameters")


@dataclass
class EvidenceItem:
    evidence_id: str
    document_id: str
    source_pdf: str
    page_start: int | None = None
    page_end: int | None = None
    pdf_page_index: int | None = None
    printed_page_number: str = ""
    char_start: int | None = None
    char_end: int | None = None
    section_number: str = ""
    section_title: str = ""
    chapter_number: str = ""
    chapter_title: str = ""
    autosar_release: str = ""
    platform: str = ""
    module: str = ""
    document_type: str = ""
    requirement_ids: list = field(default_factory=list)
    api_names: list = field(default_factory=list)
    ecu_parameters: list = field(default_factory=list)
    source_sha256: str = ""
    text: str = ""
    compressed_text: str = ""
    fused_score: float | None = None
    rerank_score: float | None = None
    exact_hit: bool = False
    rank: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_evidence(chunk: dict, rank: int | None = None) -> dict:
    item = EvidenceItem(
        evidence_id=chunk.get("chunk_id", ""),
        document_id=chunk.get("document_id", ""),
        source_pdf=chunk.get("source_pdf", ""),
        page_start=chunk.get("page_start"),
        page_end=chunk.get("page_end"),
        pdf_page_index=chunk.get("pdf_page_index"),
        printed_page_number=chunk.get("printed_page_number", "") or "",
        char_start=chunk.get("char_start"),
        char_end=chunk.get("char_end"),
        section_number=chunk.get("section_number", "") or "",
        section_title=chunk.get("section_title", "") or "",
        chapter_number=chunk.get("chapter_number", "") or "",
        chapter_title=chunk.get("chapter_title", "") or "",
        autosar_release=chunk.get("autosar_release", "") or "",
        platform=chunk.get("platform", "") or "",
        module=chunk.get("module", "") or "",
        document_type=chunk.get("document_type", "") or "",
        requirement_ids=list(chunk.get("requirement_ids") or []),
        api_names=list(chunk.get("api_names") or []),
        ecu_parameters=list(chunk.get("ecu_parameters") or []),
        source_sha256=chunk.get("source_sha256", "") or "",
        text=chunk.get("text", "") or chunk.get("normalized_text", "") or "",
        compressed_text=chunk.get("compressed", "") or "",
        fused_score=chunk.get("fused_score"),
        rerank_score=chunk.get("rerank_score"),
        exact_hit=bool(chunk.get("exact_hit", False)),
        rank=rank,
    )
    return item.to_dict()


# ---------------------------------------------------------------------------
# Exact-token guard (T028)
# ---------------------------------------------------------------------------


@dataclass
class ExactTokenReport:
    """Which exact tokens of an answer are present in the cited evidence."""

    checked: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    categories: dict[str, list[str]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.unsupported

    def to_dict(self) -> dict:
        return {"ok": self.ok, "checked": list(self.checked),
                "unsupported": list(self.unsupported),
                "categories": {k: list(v) for k, v in self.categories.items()}}


# ---------------------------------------------------------------------------
# Contract citation label: [doc, version, section, page]
# ---------------------------------------------------------------------------

_CITATION_PUNCT_RE = re.compile(r"[\[\],]")


def _citation_field(value: object, fallback: str) -> str:
    """One label field: single-line text without brackets/commas that would split it."""
    text = _WS_RE.sub(" ", str(value or "")).strip()
    text = _CITATION_PUNCT_RE.sub(" ", text).strip()
    return text or fallback


def citation_label(item: dict | EvidenceItem) -> str:
    """Render one evidence item as the contract citation ``[doc, version, section, page]``.

    ``doc`` is the document id/title, ``version`` the release/version, ``section``
    the section number/title and ``page`` the start page (``n/a`` for non-paged
    sources). Commas and brackets inside a field are replaced so the label stays
    unambiguous; an empty field becomes a placeholder instead of collapsing it.
    """
    if isinstance(item, EvidenceItem):
        item = item.to_dict()
    doc = (item.get("document_title") or item.get("title") or item.get("document_id")
           or item.get("source_pdf"))
    version = item.get("autosar_release") or item.get("version")
    section = " ".join(str(part) for part in (item.get("section_number"),
                                             item.get("section_title")) if part)
    page = item.get("page_start")
    if page is None:
        page = item.get("page")
    if page is None:
        page = item.get("printed_page_number")
    page_text = "n/a" if page in (None, "") else str(page)
    return (f"[{_citation_field(doc, 'unknown')}, {_citation_field(version, 'unknown')}, "
            f"{_citation_field(section, 'unknown')}, {_citation_field(page_text, 'n/a')}]")


def evidence_text(item: dict | EvidenceItem | str) -> str:
    """All citable text of one evidence item (content, locators and metadata)."""
    if isinstance(item, str):
        return item
    if isinstance(item, EvidenceItem):
        item = item.to_dict()
    parts = [str(item.get(key) or "") for key in _TEXT_FIELDS]
    for key in _LIST_FIELDS:
        parts.extend(str(v) for v in (item.get(key) or []))
    return "\n".join(p for p in parts if p)


def _token_category(token: str) -> str:
    if REQ_ID_RE.fullmatch(token):
        return "requirement_id"
    if _ENUM_RE.fullmatch(token):
        return "enum"
    if API_NAME_RE.fullmatch(token) or CAMEL_RE.fullmatch(token):
        return "api"
    if _HYPHEN_ID_RE.fullmatch(token):
        return "identifier"
    if NUMBER_UNIT_RE.fullmatch(token):
        return "number_unit"
    if _VERSION_RE.fullmatch(token):
        return "version"
    return "number"


def exact_token_guard(answer: str, evidence: list) -> ExactTokenReport:
    """Every ID, API name, enum value, number and unit in ``answer`` must appear
    verbatim in the cited evidence.

    Tokens are the evaluation harness's exact-token set (identifiers, API names,
    CamelCase names, numbers with units) plus ALL_CAPS enum values, dotted
    versions and bare numbers. Citation labels (``[E1]``), markdown headings,
    numbered outline markers, page references and file references
    (``pdf\\X.pdf``, ``foo/bar.py``) are formatting/locators, not claims, and
    are removed before extraction. Matching is verbatim modulo case and
    whitespace; the whitespace between a number and its unit is ignored
    ("500ms" == "500 ms").
    """
    text = _CITATION_RE.sub(" ", answer or "")
    text = _HEADING_RE.sub("", text)
    text = _LIST_MARKER_RE.sub("", text)
    text = _FILE_REF_RE.sub(" ", text)
    text = _PAGE_REF_RE.sub(" ", text)

    tokens: list[str] = []
    seen: set[str] = set()

    def add(token: str) -> None:
        token = token.strip()
        key = _WS_RE.sub(" ", token).lower()
        if key and key not in seen:
            seen.add(key)
            tokens.append(token)

    for token in extract_exact_tokens(text):
        add(token)
    for token in _ENUM_RE.findall(text):
        add(token)
    for token in _HYPHEN_ID_RE.findall(text):
        add(token)
    for token in _VERSION_RE.findall(text):
        add(token)
    for token in _BARE_NUMBER_RE.findall(text):
        # A digit run that is already part of a guarded token ("002" in
        # "MTR-002", "13.5" in "13.5 A") is not a second claim.
        if any(token in t for t in tokens):
            continue
        add(token)

    hay = "\n".join(evidence_text(e) for e in (evidence or []))
    hay_norm = _WS_RE.sub(" ", hay.lower())
    hay_compact = hay_norm.replace(" ", "")

    report = ExactTokenReport()
    for token in tokens:
        category = _token_category(token)
        report.checked.append(token)
        report.categories.setdefault(category, []).append(token)
        norm = _WS_RE.sub(" ", token.lower())
        supported = norm in hay_norm
        if not supported and category == "number_unit":
            supported = norm.replace(" ", "") in hay_compact
        if not supported:
            report.unsupported.append(token)
    return report
