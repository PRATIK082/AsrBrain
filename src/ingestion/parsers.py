"""Parser adapter layer (Part F): Docling primary (optional), PyMuPDF validator,
MinerU/Marker optional fallback, pypdf baseline. Guaranteed-default: PyMuPDF→pypdf.

Route complex pages on quality checks: scanned/low-density/table-heavy/multi-column/
parser-disagreement/missing-req-IDs/broken-APIs/missing-headings.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

FIGURE_CAP_RE = re.compile(r"^(Figure|Diagram|Equation)\s+([\d.\-]+)[:.\s]+(.{5,200})", re.I | re.M)
TABLE_CAP_RE = re.compile(r"^(Table)\s+([\d.\-]+)[:.\s]+(.{5,200})", re.I | re.M)


@dataclass
class ParsedPage:
    index: int
    text: str
    char_count: int = 0
    tables: list[dict] = field(default_factory=list)   # {caption, rows: [[cells]], page}
    figures: list[dict] = field(default_factory=list)  # {kind, number, caption, page}
    needs_review: list[str] = field(default_factory=list)
    parser: str = ""
    image_path: str | None = None
    # True when the parser only yields document-level text (docling). Page numbers
    # derived from such output are meaningless; chunking stamps NULL instead of a
    # false page 1 so citations cannot claim a page that was never measured.
    page_unknown: bool = False
    # Optional structured sidecars produced by non-PDF adapters (code / requirements).
    functions: list[dict] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    includes: list[str] = field(default_factory=list)
    macros: list[str] = field(default_factory=list)
    conditionals: list[str] = field(default_factory=list)
    requirement_items: list[dict] = field(default_factory=list)


class BaseParser:
    name = "base"

    def parse(self, path: str) -> list[ParsedPage]:
        raise NotImplementedError


def _page_flags(text: str) -> list[str]:
    flags = []
    if len(text.strip()) < 200:
        flags.append("low_text_density")
    if re.search(r"[�\x00-\x08]", text):
        flags.append("broken_encoding")
    if len(re.findall(r"\S+\s{3,}\S+", text)) > 5:
        flags.append("possible_table_heavy")
    return flags


def _extract_captions(text: str, page: int) -> tuple[list[dict], list[dict]]:
    figs = [{"kind": m.group(1).lower(), "number": m.group(2), "caption": m.group(3).strip(), "page": page}
            for m in FIGURE_CAP_RE.finditer(text)]
    tabs = [{"caption": m.group(3).strip(), "number": m.group(2), "rows": [], "page": page}
            for m in TABLE_CAP_RE.finditer(text)]
    return tabs, figs


class PyMuPDFParser(BaseParser):
    name = "pymupdf"

    def parse(self, path: str) -> list[ParsedPage]:
        import fitz
        doc = fitz.open(path)
        out = []
        for i, pg in enumerate(doc):
            t = pg.get_text() or ""
            tabs, figs = _extract_captions(t, i)
            # structured tables when available
            try:
                for tw in pg.find_tables():
                    rows = [[c.strip() for c in r] for r in tw.extract()]
                    if rows:
                        tabs.append({"caption": "", "number": "", "rows": rows, "page": i})
            except Exception:
                pass
            flags = _page_flags(t)
            if not re.search(r"\b(SWS|RS|PRS)_[A-Za-z0-9_]+", t) and len(t) > 2000:
                flags.append("missing_requirement_ids")
            out.append(ParsedPage(i, t, len(t), tabs, figs, flags, self.name))
        return out


class PypdfParser(BaseParser):
    name = "pypdf-baseline"

    def parse(self, path: str) -> list[ParsedPage]:
        from pypdf import PdfReader
        out = []
        for i, pg in enumerate(PdfReader(path).pages):
            try:
                t = pg.extract_text() or ""
            except Exception:
                t = ""
            tabs, figs = _extract_captions(t, i)
            out.append(ParsedPage(i, t, len(t), tabs, figs, _page_flags(t), self.name))
        return out


class DoclingParser(BaseParser):
    """Primary when docling is installed; otherwise raises to trigger fallback."""
    name = "docling"

    def parse(self, path: str) -> list[ParsedPage]:
        from docling.document_converter import DocumentConverter  # optional dep
        conv = DocumentConverter()
        result = conv.convert(path)
        full = result.document.export_to_text()
        # docling gives document-level text: single logical page; keep page-aware fallback text
        tabs, figs = _extract_captions(full, 0)
        pg = ParsedPage(0, full, len(full), tabs, figs, [], self.name)
        pg.page_unknown = True
        pg.needs_review.append("docling_page_provenance_collapsed")
        return [pg]


def get_parser(prefer: str = "auto") -> BaseParser:
    if prefer == "docling":
        try:
            return DoclingParser()
        except Exception:
            pass
    if prefer in ("auto", "pymupdf"):
        try:
            import fitz  # noqa
            return PyMuPDFParser()
        except Exception:
            return PypdfParser()
    return PypdfParser()


def parser_quality_report(pages: list[ParsedPage], source_pdf: str, sha: str) -> dict:
    from collections import Counter
    flags = Counter(f for p in pages for f in p.needs_review)
    return {"source_pdf": source_pdf, "sha256": sha, "parser": pages[0].parser if pages else "?",
            "page_count": len(pages),
            "pages_with_low_text": [p.index for p in pages if "low_text_density" in p.needs_review],
            "pages_requiring_ocr": [p.index for p in pages if "low_text_density" in p.needs_review],
            "tables_detected": sum(len(p.tables) for p in pages),
            "figures_detected": sum(len(p.figures) for p in pages),
            "flag_histogram": dict(flags),
            "quality_score": round(1.0 - len([p for p in pages if p.needs_review]) / max(1, len(pages)), 4)}
import os as _os


def _env_bool(name: str, default: bool = True) -> bool:
    raw = _os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


class CParser(BaseParser):
    """Tree-sitter based C/C++ source adapter (feature-flagged).

    Parses a C (or C++) translation unit and extracts functions, calls,
    includes, macros and ``#if`` configuration switches. The original source is
    retained in the page text so downstream chunking keeps the code verbatim;
    extracted symbols are also exposed as sidecars on :class:`ParsedPage`.

    Gated by ``ASRBRAIN_C_PARSER_ENABLED`` (falls back to the code-intelligence
    capability flag) so deployments can disable it without removing the code.
    """

    name = "tree-sitter-c"

    def __init__(self, enabled: bool | None = None):
        if enabled is None:
            try:
                from src.config.settings import settings
                base = bool(getattr(settings, "code_intel_enabled", True))
            except Exception:
                base = True
            enabled = _env_bool("ASRBRAIN_C_PARSER_ENABLED", base)
        self.enabled = bool(enabled)

    def _ensure_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "CParser disabled by feature flag ASRBRAIN_C_PARSER_ENABLED")

    def parse(self, path: str) -> list[ParsedPage]:
        self._ensure_enabled()
        try:
            import tree_sitter_c
            from tree_sitter import Language, Parser
        except Exception as exc:  # pragma: no cover - import guard
            raise ImportError("tree-sitter C parser not installed") from exc

        with open(path, "rb") as fh:
            source = fh.read()
        language = Language(tree_sitter_c.language())
        parser = Parser(language)
        tree = parser.parse(source)

        functions: list[dict] = []
        calls: list[str] = []
        includes: list[str] = []
        macros: list[str] = []
        conditionals: list[str] = []

        def _node_text(n) -> str:
            return source[n.start_byte:n.end_byte].decode("utf-8", "replace")

        def _walk(n) -> None:
            t = n.type
            if t == "function_definition":
                name = ""
                for c in n.children:
                    if c.type == "function_declarator":
                        for cc in c.children:
                            if cc.type == "identifier":
                                name = _node_text(cc)
                                break
                if not name:
                    # fallback: first identifier in declarator subtree
                    for c in n.children:
                        if "declarator" in c.type:
                            for cc in c.walk():
                                if cc.type == "identifier":
                                    name = _node_text(cc)
                                    break
                            if name:
                                break
                functions.append({
                    "name": name or "<anonymous>",
                    "start_line": n.start_point[0] + 1,
                    "end_line": n.end_point[0] + 1,
                })
            elif t == "call_expression":
                callee = ""
                if n.children:
                    first = n.children[0]
                    if first.type == "identifier":
                        callee = _node_text(first)
                    elif first.type in ("field_expression", "qualified_identifier"):
                        callee = _node_text(first)
                if callee and callee not in calls:
                    calls.append(callee)
            elif t == "preproc_include":
                includes.append(_node_text(n).strip())
            elif t == "preproc_def":
                if n.children and n.children[1:2]:
                    macros.append(_node_text(n.children[1]).strip())
                else:
                    macros.append(_node_text(n).strip())
            elif t in ("preproc_if", "preproc_ifdef", "preproc_ifndef", "preproc_elif"):
                first_line = _node_text(n).splitlines()[0].strip() if _node_text(n).strip() else t
                conditionals.append(first_line)

            for c in n.children:
                _walk(c)

        _walk(tree.root_node)

        text_parts = [f"// Source: {path}"]
        if includes:
            text_parts.append("// Includes:\n" + "\n".join(includes))
        if macros:
            text_parts.append("// Macros:\n" + "\n".join(macros))
        if functions:
            text_parts.append("// Functions:\n" + "\n".join(
                f"- {f['name']} (lines {f['start_line']}-{f['end_line']})" for f in functions))
        if calls:
            text_parts.append("// Calls:\n" + ", ".join(calls))
        if conditionals:
            text_parts.append("// Configuration switches:\n" + "\n".join(conditionals))
        text_parts.append("// --- source ---")
        text_parts.append(source.decode("utf-8", "replace"))
        text = "\n".join(text_parts)

        page = ParsedPage(
            index=0,
            text=text,
            char_count=len(text),
            tables=[],
            figures=[],
            needs_review=[],
            parser=self.name,
        )
        page.page_unknown = True
        page.functions = functions
        page.calls = calls
        page.includes = includes
        page.macros = macros
        page.conditionals = conditionals
        return [page]


class ReqIFParser(BaseParser):
    """Adapter for requirement exports (ReqIF XML, CSV, XLSX).

    Normalises each exported requirement into a :class:`ParsedPage` so the
    existing chunking/provenance pipeline can ingest it like any other source.
    """

    name = "reqif"

    def parse(self, path: str) -> list[ParsedPage]:
        import os
        ext = os.path.splitext(path)[1].lower()
        if ext == ".csv":
            return self._parse_csv(path)
        if ext in (".xlsx", ".xls"):
            return self._parse_xlsx(path)
        return self._parse_reqif(path)

    def _row_to_text(self, row: dict) -> str:
        lines = []
        for k, v in row.items():
            if k is None:
                continue
            key = str(k).strip()
            val = "" if v is None else str(v).strip()
            if key == "" and val == "":
                continue
            lines.append(f"{key}: {val}" if key else val)
        return "\n".join(lines).strip()

    def _parse_csv(self, path: str) -> list[ParsedPage]:
        import csv
        out: list[ParsedPage] = []
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            for i, row in enumerate(reader):
                text = self._row_to_text(row)
                if not text:
                    continue
                item = {"index": i, "fields": dict(row)}
                pg = ParsedPage(index=i, text=text, char_count=len(text),
                                tables=[], figures=[], needs_review=[],
                                parser=self.name)
                pg.page_unknown = True
                pg.requirement_items = [item]
                out.append(pg)
        if not out:
            # fall back to raw text so nothing is silently dropped
            try:
                with open(path, encoding="utf-8-sig") as fh:
                    raw = fh.read()
            except Exception:
                raw = ""
            pg = ParsedPage(index=0, text=raw, char_count=len(raw),
                            tables=[], figures=[], needs_review=[],
                            parser=self.name)
            pg.page_unknown = True
            out = [pg] if raw.strip() else []
        return out

    def _parse_xlsx(self, path: str) -> list[ParsedPage]:
        try:
            import openpyxl
        except Exception as exc:
            raise ImportError("openpyxl not installed") from exc
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        wb.close()
        if not rows:
            return []
        header = [("" if c is None else str(c)).strip() for c in rows[0]]
        out: list[ParsedPage] = []
        for i, row in enumerate(rows[1:]):
            record = {}
            for j, val in enumerate(row):
                key = header[j] if j < len(header) else f"col{j}"
                record[key] = val
            if all((v is None or str(v).strip() == "") for v in row):
                continue
            text = self._row_to_text(record)
            item = {"index": i, "fields": record}
            pg = ParsedPage(index=i, text=text, char_count=len(text),
                            tables=[], figures=[], needs_review=[],
                            parser=self.name)
            pg.page_unknown = True
            pg.requirement_items = [item]
            out.append(pg)
        return out

    def _parse_reqif(self, path: str) -> list[ParsedPage]:
        import xml.etree.ElementTree as ET

        def _local(tag: str) -> str:
            return tag.rsplit("}", 1)[-1] if "}" in tag else tag

        try:
            tree = ET.parse(path)
        except Exception:
            # maybe it's a non-xml export; fall back to raw text
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
            except Exception:
                raw = ""
            if not raw.strip():
                return []
            pg = ParsedPage(index=0, text=raw, char_count=len(raw),
                            tables=[], figures=[], needs_review=[],
                            parser=self.name)
            pg.page_unknown = True
            return [pg]

        root = tree.getroot()
        # collect SPEC-OBJECT elements anywhere in the document
        spec_objects = [el for el in root.iter() if _local(el.tag) == "SPEC-OBJECT"]
        out: list[ParsedPage] = []
        if spec_objects:
            for i, el in enumerate(spec_objects):
                ident = el.attrib.get("IDENTIFIER") or el.attrib.get("Id") or f"req-{i}"
                # gather all descendant text
                texts = []
                for sub in el.iter():
                    if sub is el:
                        continue
                    if sub.text and sub.text.strip():
                        texts.append(sub.text.strip())
                    if sub.tail and sub.tail.strip():
                        texts.append(sub.tail.strip())
                # attribute values carried in THE-VALUE attributes
                for sub in el.iter():
                    for k, v in sub.attrib.items():
                        if "VALUE" in k.upper() and v and v.strip():
                            if v.strip() not in texts:
                                texts.append(v.strip())
                body = "\n".join(texts).strip()
                text = f"ID: {ident}\n{body}".strip()
                item = {"id": ident, "text": body}
                pg = ParsedPage(index=i, text=text, char_count=len(text),
                                tables=[], figures=[], needs_review=[],
                                parser=self.name)
                pg.page_unknown = True
                pg.requirement_items = [item]
                out.append(pg)
        else:
            # No spec objects: treat whole document text as one page
            raw = "".join(t for t in root.itertext()).strip()
            if raw:
                pg = ParsedPage(index=0, text=raw, char_count=len(raw),
                                tables=[], figures=[], needs_review=[],
                                parser=self.name)
                pg.page_unknown = True
                out = [pg]
        return out
