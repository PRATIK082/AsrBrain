import csv
import os

import pytest

from src.ingestion.parsers import (
    CParser,
    ReqIFParser,
    get_parser,
    parser_quality_report,
)
from src.ingestion.pdf_extract import sha256_file


@pytest.mark.skipif(
    not os.path.exists("pdf/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf"),
    reason="SOME/IP PRS PDF not present (optional fixture)",
)
def test_adapter_extracts_tables_and_figures():
    pages = get_parser("auto").parse("pdf/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf")
    assert len(pages) > 50
    assert sum(len(p.tables) for p in pages) >= 1
    assert sum(len(p.figures) for p in pages) >= 1
    qr = parser_quality_report(pages, "pdf/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf", sha256_file("pdf/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf"))
    assert qr["tables_detected"] >= 1 and "quality_score" in qr
def _has_tree_sitter_c():
    try:
        import tree_sitter  # noqa
        import tree_sitter_c  # noqa
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _has_tree_sitter_c(), reason="tree-sitter C parser not installed")
def test_c_parser_extracts_symbols(tmp_path):
    src = tmp_path / "sample.c"
    src.write_text(
        "#include <stdio.h>\n"
        "#define MAX 4\n"
        "#if CONFIG_A\n"
        "int g;\n"
        "#endif\n"
        "int foo(int x) { return bar(x) + 1; }\n",
        encoding="utf-8",
    )
    pages = CParser().parse(str(src))
    assert isinstance(pages, list) and len(pages) >= 1
    page = pages[0]
    text = page.text
    assert "foo" in text
    assert "bar" in text or "bar" in getattr(page, "calls", [])
    assert "stdio.h" in text or any("stdio.h" in i for i in getattr(page, "includes", []))
    assert "MAX" in text or "MAX" in getattr(page, "macros", [])
    # feature flag sidecar present
    assert hasattr(page, "functions")


def test_reqif_parser_csv(tmp_path):
    p = tmp_path / "reqs.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "title", "description"])
        w.writerow(["REQ-1", "Brake control", "Apply braking force"])
    pages = ReqIFParser().parse(str(p))
    assert len(pages) == 1
    assert "REQ-1" in pages[0].text
    assert "Brake control" in pages[0].text


def test_reqif_parser_reqif(tmp_path):
    p = tmp_path / "reqs.reqif"
    p.write_text(
        '<?xml version="1.0"?>'
        '<REQ-IF xmlns="http://www.omg.org/spec/ReqIF/20110401/reqif.xsd">'
        "<CORE-CONTENT><REQ-IF-CONTENT><SPEC-OBJECTS>"
        '<SPEC-OBJECT IDENTIFIER="REQ-42">'
        "<VALUES><ATTRIBUTE-VALUE-STRING THE-VALUE=\"Handle braking\"/></VALUES>"
        "</SPEC-OBJECT>"
        "</SPEC-OBJECTS></REQ-IF-CONTENT></CORE-CONTENT>"
        "</REQ-IF>",
        encoding="utf-8",
    )
    pages = ReqIFParser().parse(str(p))
    assert len(pages) >= 1
    assert any("REQ-42" in pg.text for pg in pages)


@pytest.mark.skipif(
    not __import__("importlib").util.find_spec("openpyxl"),
    reason="openpyxl not installed",
)
def test_reqif_parser_xlsx(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["id", "title", "description"])
    ws.append(["REQ-9", "Steering", "Provide steering torque"])
    path = tmp_path / "reqs.xlsx"
    wb.save(path)
    pages = ReqIFParser().parse(str(path))
    assert len(pages) == 1
    assert "REQ-9" in pages[0].text
    assert "Steering" in pages[0].text
