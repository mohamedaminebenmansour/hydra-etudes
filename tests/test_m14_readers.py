"""M14 readers (CSV, XLSX, text PDF) and the writer: same files as import-pl."""

import csv
import json
from pathlib import Path

import pytest

import test_m10_pdf_import as t10
from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m10_reseau.profile import load_profile
from hydra_etudes.m14_profil.model import CONFIRMED, REPAIRED
from hydra_etudes.m14_profil.readers import ReadError, read_file
from hydra_etudes.m14_profil.readers.pdf_text import from_import_result
from hydra_etudes.m14_profil.writer import write_profiles

DEMO = Path(__file__).resolve().parents[1] / "data" / "demo" / "DEMO_profil_synthetique.csv"
KEYS = {"generator", "disclaimer", "source_pdf", "status", "flags", "title", "usage", "kind",
        "layout", "plan", "from", "to", "DE_mm", "PN_bar", "pipes", "sheets", "sheets_announced",
        "pages", "length_m", "points_printed", "counts", "dropped", "equipment", "structures"}  # fmt: skip


def test_demo_csv_is_read_with_its_meta_file():
    (p,) = read_file(DEMO)
    assert len(p.points) == 50 and p.reader == "table"
    second = p.points[1]  # row 2 of the file: 24.00 / 198.23 / 197.18 / 1.05
    assert [second.pk.value, second.tn.value, second.projet.value, second.depth.value] == [
        24.0, 198.23, 197.18, 1.05]  # fmt: skip
    assert (p.title.DE_mm, p.title.PN_bar) == (110, 10)
    assert [e["name"] for e in p.equipment][:2] == ["Ventouse", "Vidange"]
    rep = p.reading_report
    assert rep["cells"] == 250 and rep[CONFIRMED] == 250 and rep["review_cells"] == []


def test_csv_semicolon_decimal_comma_no_depth_column(tmp_path):
    f = tmp_path / "essai.csv"
    f.write_text("N°;Abscisses;Altitudes TN;Altitudes Projet\n"
                 "P01;0,00;100,00;98,80\nP02;25,50;99,40;98,20\nP03;55,75;98,70;97,55\n"
                 "P04;65,75;98,00;96,85\nP05;80,00;97,50;96,30\nP06;100,00;97,00;95,80\n",
                 encoding="utf-8")  # fmt: skip
    (p,) = read_file(f)
    assert [q.pk.value for q in p.points] == [0, 25.5, 55.75, 65.75, 80, 100]
    # depth = TN - projet: 100.00 - 98.80 = 1.20 ; 97.00 - 95.80 = 1.20
    assert p.points[0].depth.value == pytest.approx(1.20) and p.points[5].depth.value == pytest.approx(1.2)
    assert p.points[2].name == "P03" and p.points[2].number.value == 3


def test_xlsx_french_headers(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Profil en long PL 1"])  # a line above the header
    ws.append(["Numéros des points", "Abscisses", "Altitudes TN", "Altitudes Projet",
               "Ecarts Projet - TN", "Distances partielles"])  # fmt: skip
    ws.append(["P01", 0.0, 100.0, 98.8, 1.2, None])
    ws.append(["P02", 25.5, 99.4, 98.2, 1.2, 25.5])
    ws.append(["P03", 55.8, 98.7, 97.55, 1.15, 30.25])  # 25.50 + 30.25 = 55.75, 0.05 away
    f = tmp_path / "pl1.xlsx"
    wb.save(f)
    (p,) = read_file(f)
    assert len(p.points) == 3 and p.points[2].partial.value == pytest.approx(30.25)
    assert [c["field"] for c in p.reading_report["review_cells"]] == ["pk"]
    assert any("à vérifier" in x for x in p.flags)


def test_missing_columns_and_formats_give_french_messages(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    with pytest.raises(ReadError, match="En-têtes"):
        read_file(f)
    (tmp_path / "x.dwg").write_bytes(b"")
    with pytest.raises(ReadError, match="DXF"):
        read_file(tmp_path / "x.dwg")
    with pytest.raises(ReadError, match="introuvable"):
        read_file(tmp_path / "absent.csv")


def test_writer_gives_the_import_pl_files(tmp_path):
    (p,) = read_file(DEMO)
    (r,) = write_profiles([p], tmp_path)
    assert r.status == pi.OK
    rows = list(csv.reader((tmp_path / f"{r.name}.csv").read_text(encoding="utf-8").splitlines()))
    assert tuple(rows[0]) == ("point", "pk_m", "tn_m_ngt", "projet_m_ngt", "profondeur_m", "source_note")
    assert len(rows) == 51 and rows[2][:5] == ["2", "24.00", "198.23", "197.18", "1.05"]
    meta = json.loads((tmp_path / f"{r.name}.meta.json").read_text(encoding="utf-8"))
    assert KEYS <= set(meta) and meta["reading_report"]["cells"] == 250
    assert meta["length_m"] == pytest.approx(rows[-1] and float(rows[-1][1]), rel=0.01)
    assert len(load_profile(tmp_path / f"{r.name}.csv").points) == 50  # M10 reads it unchanged


def test_text_pdf_result_is_wrapped():
    (r,) = pi.import_texts([t10.make_sheet(t10.ROWS)], "essai.pdf")
    p = from_import_result(r)
    assert [q.pk.value for q in p.points] == [0, 30, 70, 100, 110, 150]
    assert (p.title.type, p.title.DE_mm, p.title.PN_bar) == ("gravity", 160, 16)
    assert all(c.status == CONFIRMED for q in p.points for c in q.cells().values()
               if c.value is not None and c is not q.partial)  # fmt: skip
    assert p.points[3].depth.value == pytest.approx(1.10)


def test_scanned_pdf_gives_a_status_not_a_profile(tmp_path):
    (r,) = pi.import_texts([[]], "scan.pdf")
    p = from_import_result(r)
    assert p.points == [] and p.status == pi.SCANNED
    (out,) = write_profiles([p], tmp_path)
    assert out.csv_text is None and out.meta["status"] == pi.SCANNED
    assert not list(tmp_path.glob("*.csv"))


def test_repaired_cell_is_written_with_its_note(tmp_path):
    from hydra_etudes.m14_profil.model import ReadPoint, ReadProfile, ReadValue

    rows = [(1, 0.0, 100.0, 98.8, 1.2), (2, 25.5, 99.4, "98.2?", 1.2), (3, 55.75, 98.7, 97.55, 1.15),
            (4, 65.75, 98.0, 96.85, 1.15), (5, 80.0, 97.5, 96.3, 1.2), (6, 100.0, 97.0, 95.8, 1.2)]  # fmt: skip
    from hydra_etudes.m14_profil.readers.base import finalize

    pts = []
    for n, pk, tn, pr, d in rows:
        q = ReadPoint()
        q.number, q.pk, q.tn = ReadValue.from_raw(n), ReadValue.from_raw(pk), ReadValue.from_raw(tn)
        q.projet, q.depth = ReadValue.from_raw(pr), ReadValue.from_raw(d)
        pts.append(q)
    prof = finalize(ReadProfile("essai", "essai.png", "test", pts))
    assert prof.points[1].projet.status == REPAIRED
    (r,) = write_profiles([prof], tmp_path)
    line = r.csv_text.splitlines()[2].split(",", 5)
    assert line[3] == "98.20" and "projet déduit" in line[5]
    assert r.meta["reading_report"][REPAIRED] == 1
