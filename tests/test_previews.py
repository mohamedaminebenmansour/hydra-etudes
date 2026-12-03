"""Previews of the output files (spec_studio §5.10): hand-calculated formulas, DXF, text."""

import openpyxl
import pytest

from hydra_etudes import m7_drawing
from hydra_etudes.previews import FormulaError, Workbook, drawing_preview, sheet_preview
from hydra_etudes.previews import text_preview as text

REL = 0.01


@pytest.fixture()
def book(tmp_path):
    """Two sheets with the kinds of formulas written by m8_quantities and report_xlsx."""
    wb = openpyxl.Workbook()
    first, data = wb.active, wb.create_sheet("Data")
    first.title = "Summary"
    for row in (("shaft", 12.5, 25), ("wall", 4, 24), ("shaft", 7.5, 25), (None, "text", None)):
        data.append(row)
    path = tmp_path / "book.xlsx"

    def make(*formulas):
        for i, f in enumerate(formulas, 1):
            first[f"A{i}"] = f
        wb.save(path)
        return path

    return make


@pytest.mark.parametrize(
    "formula, expected",
    [
        ("=SUM(Data!B1:B4)", 24.0),  # 12.5 + 4 + 7.5, the text is ignored
        ("=Data!B1*Data!C1", 312.5),
        ('=SUMIF(Data!A1:A4,"shaft",Data!B1:B4)', 20.0),
        ('=COUNTIF(Data!B1:B4,"<"&Data!B3)', 1),  # 4 < 7.5; 7.5 is not < 7.5
        ('=COUNTIF(Data!A1:A4,"wall")', 1),
        ("=COUNTA(Data!A1:A4)", 3),
        ("=MIN(Data!$B$1:$B$4)+MAX(Data!B1:B4)/5", 6.5),  # 4 + 12.5 / 5
        ("=(Data!B2-Data!B1)/ABS(Data!B2-10)*100", -8.5 / 6 * 100),
        ("=2+3*4-6/2-1", 10.0),  # left to right, products first
        ("=IF(0=0,0,1/0)", 0),  # the other branch is not computed
        ('=IF(AND(Data!B2>=1,Data!B2<=MAX(2,3)),"OK","NOT OK")', "NOT OK"),
    ],
)
def test_formulas(book, formula, expected):
    value = Workbook(book(formula)).value("Summary", "A1")
    assert value == (expected if isinstance(expected, str) else pytest.approx(expected, rel=REL))


def test_unknown_formula_stays_a_text(book):
    path = book("=VLOOKUP(1,Data!A1:B4,2)", "=1/0", "=1+", "=Data!B2")
    with pytest.raises(FormulaError):
        Workbook(path).value("Summary", "A1")
    rows = [row[0] for row in sheet_preview(path)["rows"]]
    assert [r["value"] for r in rows] == ["=VLOOKUP(1,Data!A1:B4,2)", "=1/0", "=1+", 4]
    assert rows[3]["formula"] == "=Data!B2"


def test_text_preview_is_cut(tmp_path):
    path = tmp_path / "a.inp"
    path.write_text("\n".join(f"line {i}" for i in range(1000)), encoding="utf-8")
    p = text(path)
    assert (p["shown"], p["lines"]) == (300, 1000)
    assert p["text"].splitlines()[-1] == "line 299"


def test_drawing_text_cannot_inject_markup(tmp_path):
    """Texts are drawn as outlines: nothing of their content is written in the SVG."""
    import ezdxf

    doc = ezdxf.new("R2010", setup=True)
    for name in m7_drawing.LAYERS:
        doc.layers.add(name)
    doc.modelspace().add_text("<script>alert(1)</script>", height=1)
    doc.saveas(tmp_path / "a.dxf")
    svg = drawing_preview(tmp_path / "a.dxf")["svg"]
    assert "<svg" in svg and "<path" in svg and "script" not in svg
