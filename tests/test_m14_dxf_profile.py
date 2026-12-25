"""M14 P2: DXF profile drawing (synthetic, built with ezdxf), DWG without / with a converter."""

from pathlib import Path

import ezdxf
import pytest

from hydra_etudes.m14_profil.model import CONFIRMED
from hydra_etudes.m14_profil.readers import ReadError, dwg, read_file
from hydra_etudes.m14_profil.readers.dxf_profile import is_profile_drawing

ROWS = [("number", "Numéro de profils", 40), ("tn", "ALTITUDES  T.N", 35),
        ("projet", "Altitudes Projet", 30), ("depth", "Écarts Projet - TN", 25),
        ("pk", "abscisses", 20), ("partial", "Distances partielles", 15)]  # fmt: skip
TICKS = [20, 40, 60, 80]
# hand-written table: P4 is printed at the end of sheet 1 and at the start of sheet 2
SHEET1 = {"number": ["P1", "P2", "P3", "P4"], "tn": [100.00, 99.40, 98.70, 98.00],
          "projet": [98.80, 98.20, 97.55, 96.85], "depth": [1.20, 1.20, 1.15, 1.15],
          "pk": [0.00, 25.50, 55.75, 65.75], "partial": ["", 25.50, 30.25, 10.00]}  # fmt: skip
SHEET2 = {"number": ["P4", "P5", "P6"], "tn": [98.00, 97.50, 97.00],
          "projet": [96.85, 96.30, 95.80], "depth": [1.15, 1.20, 1.20],
          "pk": [65.75, 80.00, 100.00], "partial": ["", 14.25, 20.00]}  # fmt: skip


def _fmt(v):
    return v if isinstance(v, str) else f"{v:.2f}"


def _sheet(doc, msp, data, dy, title, rotated=(), mtext=(), attrib=()):
    for _key, label, y in ROWS:
        msp.add_text(label, dxfattribs={"insert": (2, y + dy), "height": 2})
    for x in TICKS[: len(data["number"])]:
        msp.add_line((x, 12 + dy), (x, 43 + dy))
    msp.add_line((0, 12 + dy), (100, 12 + dy))  # horizontal rule: not a tick
    for key, _, y in ROWS:
        for x, v in zip(TICKS, data[key], strict=False):
            if v == "":
                continue
            txt = _fmt(v)
            if key in rotated:
                t = msp.add_text(txt, dxfattribs={"height": 2, "rotation": 90})
                t.set_placement((x, y + dy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
            elif key in mtext:
                msp.add_mtext(txt, dxfattribs={"char_height": 2, "rotation": 90,
                                                   "insert": (x, y + dy), "attachment_point": 5})  # fmt: skip
            elif key in attrib:
                msp.add_blockref("VAL", (x - 3, y + dy - 1), dxfattribs={}).add_auto_attribs({"V": txt})
            else:
                t = msp.add_text(txt, dxfattribs={"height": 2})
                t.set_placement((x, y + dy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    for k, line in enumerate(title):
        msp.add_text(line, dxfattribs={"insert": (2, 8 + dy - 3 * k), "height": 2})


@pytest.fixture
def drawing(tmp_path) -> Path:
    doc = ezdxf.new("R2010")
    blk = doc.blocks.new("VAL")
    blk.add_attdef("V", (0, 0), "0", dxfattribs={"height": 2})
    msp = doc.modelspace()
    _sheet(doc, msp, SHEET1, 0, ["PROFIL EN LONG PL 1 - CONDUITE DE REFOULEMENT",
                                 "DE 110 PEHD PN 10  Feuille n° 1/2",
                                 "DU P.K: P1 AU P.K: P6"], rotated=("pk",))  # fmt: skip
    _sheet(doc, msp, SHEET2, -100, ["PROFIL EN LONG PL 1 - CONDUITE DE REFOULEMENT",
                                    "DE 110 PEHD PN 10  Feuille n° 2/2"],
           rotated=("pk",), mtext=("tn",), attrib=("projet",))  # fmt: skip
    msp.add_text("Ouvrage de ventouse", dxfattribs={"insert": (52, 47), "height": 2})
    msp.add_text("Vidange", dxfattribs={"insert": (35, -52), "height": 2})
    f = tmp_path / "profil_PL1.dxf"
    doc.saveas(f)
    return f


def test_two_sheets_rotated_texts_joined(drawing):
    assert is_profile_drawing(drawing)
    (p,) = read_file(drawing)
    assert p.reader == "dxf_profile" and len(p.points) == 6  # P4 repeated at the joint, dropped
    assert [q.name for q in p.points] == ["P1", "P2", "P3", "P4", "P5", "P6"]
    assert [q.pk.value for q in p.points] == [0, 25.5, 55.75, 65.75, 80, 100]
    assert [q.tn.value for q in p.points] == [100, 99.4, 98.7, 98, 97.5, 97]
    assert [q.projet.value for q in p.points] == [98.8, 98.2, 97.55, 96.85, 96.3, 95.8]
    # depth = TN - projet: 98.70 - 97.55 = 1.15 ; 97.50 - 96.30 = 1.20
    assert [q.depth.value for q in p.points] == [1.2, 1.2, 1.15, 1.15, 1.2, 1.2]
    assert p.points[4].partial.value == pytest.approx(14.25)  # 65.75 + 14.25 = 80.00
    assert p.points[0].partial.value is None
    assert any(s.id == "M14.JOIN.1" for s in p.repair_steps)
    rep = p.reading_report
    assert rep["cells"] == 30 and rep[CONFIRMED] == 30 and rep["review_cells"] == []
    assert all(c.confidence >= 0.9 for q in p.points for c in q.cells().values() if c.value is not None)


def test_title_equipment_and_source_box(drawing):
    (p,) = read_file(drawing)
    t = p.title
    assert (t.type, t.DE_mm, t.PN_bar, t.pl, t.sheet_total) == ("refoulement", 110, 10, 1, 2)
    assert (t.from_point, t.to_point) == ("P1", "P6")
    assert [(e["name"], e["nearest_point"], e["pk_approx_m"]) for e in p.equipment] == [
        ("Ventouse", 3.0, 55.75), ("Vidange", 5.0, 80.0)]  # fmt: skip
    x0, y0, x1, y1 = p.points[1].tn.source_box.rect  # P2 TN "99.40" centred on x = 40, y = 35
    assert x0 < 40 < x1 and y0 < 35 < y1 and (x1 - x0) > (y1 - y0)  # horizontal text
    x0, y0, x1, y1 = p.points[1].pk.source_box.rect  # rotated 90: taller than wide
    assert x0 < 40 < x1 and y0 < 20 < y1 and (y1 - y0) > (x1 - x0)


def test_misread_value_goes_to_review(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    bad = {**SHEET1, "projet": [98.80, 98.20, 97.95, 96.85]}  # 98.70 - 1.15 = 97.55, not 97.95
    _sheet(doc, msp, bad, 0, [])
    f = tmp_path / "bad.dxf"
    doc.saveas(f)
    (p,) = read_file(f)
    assert p.reading_report["review"] == 1 and p.points[2].projet.status == "review"


def test_plan_dxf_is_not_a_profile(tmp_path):
    doc = ezdxf.new("R2010")
    doc.modelspace().add_line((0, 0), (100, 0))
    doc.modelspace().add_text("Réservoir", dxfattribs={"insert": (0, 0), "height": 2})
    f = tmp_path / "plan.dxf"
    doc.saveas(f)
    assert not is_profile_drawing(f)
    with pytest.raises(ReadError, match="tableau de profil en long"):
        read_file(f)


def test_dwg_without_converter_message(tmp_path, monkeypatch):
    monkeypatch.setattr(dwg.shutil, "which", lambda name: None)
    f = tmp_path / "x.dwg"
    f.write_bytes(b"AC1027")
    with pytest.raises(ReadError) as e:
        read_file(f)
    assert e.value.args[0].startswith(
        "Exportez le DWG en DXF (AutoCAD : ENREGISTRER SOUS → DXF) ou en PDF avec PDFSHX = 1.")
    assert "LibreDWG" in e.value.args[0]


def test_dwg2dxf_is_found_on_the_path(drawing, tmp_path, monkeypatch):
    f = tmp_path / "profil_PL1.dwg"
    f.write_bytes(b"AC1032")
    monkeypatch.setattr(dwg.shutil, "which", lambda name: f"/opt/{name}")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        Path(cmd[3]).write_bytes(drawing.read_bytes())

    monkeypatch.setattr(dwg.subprocess, "run", fake_run)
    (p,) = read_file(f)
    assert calls[0][0] == "/opt/dwg2dxf" and calls[0][-1] == str(f) and len(p.points) == 6


@pytest.mark.parametrize("kind", ["oda_file_converter", "dwg2dxf"])
def test_dwg_with_mocked_converter(drawing, tmp_path, monkeypatch, kind):
    exe = tmp_path / "converter.exe"
    exe.write_text("x")
    dwg_file = tmp_path / "profil_PL1.dwg"
    dwg_file.write_bytes(b"AC1027")
    cfg = {"oda_file_converter": "", "dwg2dxf": "", "output_version": "ACAD2018", "timeout_s": 5}
    cfg[kind] = str(exe)
    monkeypatch.setattr(dwg, "load_config", lambda name: {"dwg": cfg})
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        out = Path(cmd[2]) / "profil_PL1.dxf" if kind == "oda_file_converter" else Path(cmd[3])
        out.write_bytes(drawing.read_bytes())

    monkeypatch.setattr(dwg.subprocess, "run", fake_run)
    (p,) = read_file(dwg_file)
    assert calls and calls[0][0] == str(exe)
    assert p.source == "profil_PL1.dwg" and p.reader == "dwg+dxf_profile" and len(p.points) == 6


def test_dwg_converter_failure_is_french(tmp_path, monkeypatch):
    exe = tmp_path / "c.exe"
    exe.write_text("x")
    f = tmp_path / "a.dwg"
    f.write_bytes(b"AC1027")
    cfg = {"oda_file_converter": str(exe), "dwg2dxf": "", "output_version": "ACAD2018", "timeout_s": 5}
    monkeypatch.setattr(dwg, "load_config", lambda name: {"dwg": cfg})
    monkeypatch.setattr(dwg.subprocess, "run", lambda *a, **k: None)  # converter writes nothing
    with pytest.raises(ReadError, match="aucun DXF"):
        read_file(f)
