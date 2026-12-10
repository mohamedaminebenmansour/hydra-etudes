"""M14 P3: OCR reader of a PDF without text. The PDF is generated here: every character is a drawn
path (matplotlib TextPath, rotated 90 degrees in the table), one value overlaps its neighbour by a char.

(a) public: grid, rows, crops and the whole pipeline with a FAKE engine fed from the known truth;
(b) `ocr`: real Tesseract on the same PDF (skipped with a reason when missing);
(c) private: PROFIL_ABD_FINAL.pdf (skipped with a reason when missing).
Never fails the suite because the OCR libraries or Tesseract are absent.
"""

import json
from pathlib import Path

import numpy as np
import pytest

pdfium = pytest.importorskip("pypdfium2", reason="pypdfium2 absent (extra [ocr])")
pytest.importorskip("matplotlib")

from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import PathPatch, Rectangle  # noqa: E402
from matplotlib.textpath import TextPath  # noqa: E402
from matplotlib.transforms import Affine2D  # noqa: E402

from hydra_etudes.m14_profil.model import CONFIRMED, REPAIRED  # noqa: E402
from hydra_etudes.m14_profil.readers import ReadError, ocr, read_file  # noqa: E402
from hydra_etudes.m14_profil.writer import write_profiles  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
W, H = 470.0, 380.0
X0, SEP, TICK0, DX, ROW_H, Y_TOP = 20.0, 110.0, 130.0, 30.0, 28.0, 250.0
ROWS = [("number", "Numéro de profils"), ("tn", "Altitudes TN"), ("projet", "Altitudes Projet"),
        ("depth", "Ecarts Projet - TN"), ("pk", "Abscisses"), ("partial", "Distances partielles")]  # fmt: skip
SHEETS = [  # hand-written: P4 ends sheet 1 and starts sheet 2
    {"number": ["P1", "P2", "P3", "P4"], "tn": ["571.60", "570.90", "570.20", "569.50"],
     "projet": ["570.15", "569.65", "569.05", "568.35"], "depth": ["1.45", "1.25", "1.15", "1.15"],
     "pk": ["0.00", "25.50", "55.75", "65.75"], "partial": ["", "25.50", "30.25", "10.00"]},
    {"number": ["P4", "P5", "P6"], "tn": ["569.50", "569.00", "568.50"],
     "projet": ["568.35", "567.80", "567.30"], "depth": ["1.15", "1.20", "1.20"],
     "pk": ["65.75", "80.00", "100.00"], "partial": ["", "14.25", "20.00"]},
]  # fmt: skip
TITLES = [["PROFIL EN LONG PL 1 FEUILLE N° 1/2", "CONDUITE DE REFOULEMENT DE160 PEHD PN20"],
          ["PROFIL EN LONG PL 1 FEUILLE N° 2/2", "CONDUITE DE REFOULEMENT DE160 PEHD PN20"]]  # fmt: skip
EQUIPMENT = [[(2, "Ventouse")], [(1, "Vidange")]]  # (column, label) per sheet
OVERLAP = (0, 2, "projet")  # sheet, column, row: last digit pokes into the TN row above
CHAR = 6.0  # size of the value characters (pt)


def _text(ax, s, x, y, size, rot=0.0):
    tr = Affine2D().rotate_deg(rot).translate(x, y) + ax.transData
    ax.add_patch(PathPatch(TextPath((0, 0), s, size=size), transform=tr, fc="k", ec="k", lw=0.05))


def _line(ax, x0, y0, x1, y1):
    ax.plot([x0, x1], [y0, y1], color="k", lw=0.5, solid_capstyle="butt")


def _build_pdf(path: Path) -> None:
    with PdfPages(path) as pdf:
        for si, data in enumerate(SHEETS):
            fig = Figure(figsize=(W / 72, H / 72))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(0, W)
            ax.set_ylim(0, H)
            ax.axis("off")
            ys = [Y_TOP - k * ROW_H for k in range(7)]
            n = len(data["number"])
            x1 = TICK0 + DX * (n - 1) + 15
            for y in ys:
                _line(ax, X0, y, x1, y)
            for x in [X0, SEP, x1]:
                _line(ax, x, ys[-1], x, ys[0])
            for j in range(n):
                _line(ax, TICK0 + DX * j, ys[-1], TICK0 + DX * j, ys[0])
            for k, (_f, label) in enumerate(ROWS):
                _text(ax, label, X0 + 4, ys[k] - ROW_H / 2 - 2, 6.0)
            for k, (f, _l) in enumerate(ROWS):
                for j, v in enumerate(data[f]):
                    if not v:
                        continue
                    y0 = ys[k + 1] + 3.0
                    if (si, j, f) == OVERLAP:
                        y0 = ys[k + 1] + 10.5  # ends 3.5 pt into the row above
                    _text(ax, v, TICK0 + DX * j + 1.5 + 0.73 * CHAR, y0, CHAR, rot=90)
            for j, label in EQUIPMENT[si]:
                _text(ax, label, TICK0 + DX * j + 1.5 + 5.1, Y_TOP + 12, 7.0, rot=90)
            ax.add_patch(Rectangle((X0, 20), 430, 52, fill=False, lw=0.5))  # title frame
            for k, line in enumerate(TITLES[si]):
                _text(ax, line, X0 + 6, 52 - 20 * k, 8.0)
            pdf.savefig(fig)


@pytest.fixture(scope="module")
def pdf_path(tmp_path_factory):
    p = tmp_path_factory.mktemp("ocr") / "stroke_profile.pdf"
    _build_pdf(p)
    return p


def _truth(sheet: int, f: str, col: int) -> str:
    return SHEETS[sheet][f][col]


class FakeEngine:
    """Answers from the known truth by cell, like a perfect OCR, except the overlapped cell (last digit
    lost, as Tesseract does). Keeps every image it was given."""

    def __init__(self):
        self.calls = []

    def __call__(self, img, info):
        self.calls.append((img, info))
        if info.kind == "label":
            return ROWS[info.col][1]
        if info.kind == "value":
            txt = _truth(info.sheet, info.field, info.col)
            if (info.sheet, info.col, info.field) == OVERLAP:
                return txt[:-1]
            return txt
        if info.kind == "title":
            return TITLES[info.sheet][info.col]
        if info.kind == "text":
            x = (info.rect[0] + info.rect[2]) / 2
            for j, label in EQUIPMENT[info.sheet]:
                if abs(x - (TICK0 + DX * j + 4)) < 8:
                    return label
        return ""


def _grid(pdf_path, page=0):
    cfg = ocr._cfg()
    doc = pdfium.PdfDocument(str(pdf_path))
    pg = doc[page]
    low = ocr.Region(pg, (0, 0, W, H), cfg["locate_dpi"])
    blocks = ocr.table_blocks(ocr.horizontal_lines(low, cfg, 200), W, H, cfg)
    grid = ocr.build_grid(low, blocks[0], cfg)
    return doc, blocks, grid


def test_grid_found_from_image_lines(pdf_path):
    _doc, blocks, grid = _grid(pdf_path)
    assert len(blocks) == 1 and len(blocks[0]) == 7  # 7 borders = 6 rows (title frame is not a table)
    expected_y = [H - (Y_TOP - k * ROW_H) for k in range(7)]
    assert grid.ys == pytest.approx(expected_y, abs=0.6)
    assert grid.separator == pytest.approx(SEP, abs=0.8)
    assert grid.ticks == pytest.approx([TICK0 + DX * j for j in range(4)], abs=0.8)
    assert grid.x0 == pytest.approx(X0, abs=0.8) and grid.n_bands == 6
    # crop of column j: half a spacing each side of its tick
    assert grid.columns[1] == pytest.approx((TICK0 + DX * 0.5, TICK0 + DX * 1.5), abs=1.0)


def test_render_is_at_least_1200_dpi(pdf_path):
    doc, _b, grid = _grid(pdf_path)
    reg = ocr.Region(doc[0], (grid.columns[0][0], grid.top, grid.columns[0][1], grid.bottom), 1200)
    assert reg.sx >= 1200 / 72 * 0.98 and reg.sy >= 1200 / 72 * 0.98
    assert reg.img.shape[0] > 2700  # 168 pt at 1200 dpi


def test_pipeline_with_fake_engine(pdf_path, tmp_path):
    eng = FakeEngine()
    [prof] = ocr.read_pdf_ocr(pdf_path, engine=eng)
    # crop geometry: every value cell was rotated (text now runs left to right) and is not empty
    values = [(i, c) for i, c in eng.calls if c.kind == "value"]
    assert len(values) == 6 * 7 - 2  # 2 sheets x 6 rows x columns, minus the 2 empty first partial cells
    for img, info in values:
        ys, xs = np.nonzero(img < 128)
        assert xs.max() - xs.min() > 1.3 * (ys.max() - ys.min()), (info.field, info.col)
        assert img.dtype == np.uint8 and img[0, 0] == 255
    n_lines = [c for _i, c in eng.calls if c.kind == "title"]
    assert len(n_lines) == 4  # two lines per sheet, the frame lines are erased
    # the product
    assert [p.name for p in prof.points] == ["P1", "P2", "P3", "P4", "P5", "P6"]
    truth = {"tn": [571.60, 570.90, 570.20, 569.50, 569.00, 568.50],
             "projet": [570.15, 569.65, 569.05, 568.35, 567.80, 567.30],
             "depth": [1.45, 1.25, 1.15, 1.15, 1.20, 1.20],
             "pk": [0.0, 25.5, 55.75, 65.75, 80.0, 100.0]}  # fmt: skip
    for f, vals in truth.items():
        assert [getattr(p, f).value for p in prof.points] == pytest.approx(vals, abs=1e-9)
    assert prof.reader == "ocr" and prof.title.type == "refoulement"
    assert prof.title.DE_mm == 160 and prof.title.PN_bar == 20 and prof.title.pl == 1
    assert [s.index for s in prof.sheets] == [1, 2]
    # joint P4 checked and dropped; hidden digit given by TN - ecart: repaired, others confirmed
    assert prof.points[2].projet.status == REPAIRED and prof.points[2].projet.raw == "569.0?"
    assert prof.points[3].tn.status == CONFIRMED
    rep = prof.reading_report
    assert rep["repaired"] == 1 and rep["review"] == 0 and rep["review_cells"] == []
    assert rep["cells"] == 6 * 5
    # source boxes: page + rectangle
    box = prof.points[0].tn.source_box
    assert box.page == 1 and box.rect[3] > box.rect[1]
    # equipment labels above the table go to the nearest column
    eq = {(e["name"], e["nearest_point"]) for e in prof.equipment}
    assert eq == {("Ventouse", 3), ("Vidange", 5)}
    # files exactly as import-pl + reading_report
    [res] = write_profiles([prof], tmp_path)
    meta = json.loads((tmp_path / f"{res.name}.meta.json").read_text(encoding="utf-8"))
    assert meta["reading_report"]["repaired"] == 1 and meta["type"] == "refoulement"
    lines = (tmp_path / f"{res.name}.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 7 and lines[3].split(",")[:4] == ["3", "55.75", "570.20", "569.05"]


def test_read_file_goes_to_ocr_when_no_text_layer(pdf_path, monkeypatch):
    monkeypatch.setattr(ocr, "tesseract_engine", lambda cfg=None: FakeEngine())
    [prof] = read_file(pdf_path)
    assert prof.reader == "ocr" and len(prof.points) == 6


def test_missing_tesseract_gives_french_install_message(pdf_path, monkeypatch):
    monkeypatch.setattr(ocr, "find_tesseract", lambda cfg=None: None)
    with pytest.raises(ReadError) as exc:
        read_file(pdf_path)
    msg = exc.value.args[0]
    assert "Tesseract" in msg or "pytesseract" in msg
    assert "installe" in msg.lower()
    if "UB-Mannheim" in msg:
        assert "apt install tesseract-ocr" in msg


# --------------------------------------------------------------------------- #
# (b) real Tesseract on the generated PDF
# --------------------------------------------------------------------------- #

_ok, _why = ocr.ocr_status()


@pytest.mark.ocr
@pytest.mark.skipif(not _ok, reason=_why or "OCR indisponible")
def test_real_tesseract_on_generated_pdf(pdf_path):
    [prof] = ocr.read_pdf_ocr(pdf_path)
    assert [p.number.value for p in prof.points] == [1, 2, 3, 4, 5, 6]
    for f, vals in {"tn": [571.60, 570.90, 570.20, 569.50, 569.00, 568.50],
                    "pk": [0.0, 25.5, 55.75, 65.75, 80.0, 100.0]}.items():  # fmt: skip
        got = [getattr(p, f).value for p in prof.points]
        assert got == pytest.approx(vals, abs=0.011)
    assert prof.reading_report["review"] <= 3
    assert {e["name"] for e in prof.equipment} >= {"Ventouse"}


# --------------------------------------------------------------------------- #
# (c) private: the client PDF
# --------------------------------------------------------------------------- #

PRIVATE = ROOT / "data" / "real" / "guattar" / "PROFIL_ABD_FINAL.pdf"
TRUTH = ROOT / "data" / "real" / "guattar" / "PL1_guattar_messiouta_refoulement.csv"


@pytest.mark.ocr
@pytest.mark.skipif(not PRIVATE.is_file(), reason="PDF privé absent : data/real/guattar/PROFIL_ABD_FINAL.pdf")
@pytest.mark.skipif(not _ok, reason=_why or "OCR indisponible")
def test_private_guattar_pl1_identical_to_hand_reading():
    import csv

    profiles = read_file(PRIVATE)
    assert len(profiles) == 3
    pl1 = next(p for p in profiles if p.title.pl == 1)
    truth = list(csv.DictReader(TRUTH.open(encoding="utf-8")))
    assert len(pl1.points) == len(truth) == 73
    for p, row in zip(pl1.points, truth, strict=True):
        assert p.number.value == int(row["point"])
        assert p.pk.value == pytest.approx(float(row["pk_m"]), abs=0.006)
        assert p.tn.value == pytest.approx(float(row["tn_m_ngt"]), abs=0.006)
        assert p.projet.value == pytest.approx(float(row["projet_m_ngt"]), abs=0.006)
    assert pl1.reading_report["review"] <= 5
    vent = sorted(e["nearest_point"] for e in pl1.equipment if e["name"] == "Ventouse")
    assert vent == [18, 37, 60]
