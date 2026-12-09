"""M10 import of "profil en long" PDFs: synthetic sheets with invented numbers, then the real
PL-07 drawing (private data: skipped when absent).
"""

import csv
import io
import json
from pathlib import Path

import pytest

from hydra_etudes.__main__ import main
from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m10_reseau.profile import load_profile, parse_profile

REAL = Path(__file__).resolve().parents[1] / "data" / "real"
PT_PER_M = 72 / 25.4  # scale 1/1000
X0, BAND = 250.0, 28.35
LABELS = {
    "number": "Numéros des points TN",
    "tn": "Altitudes TN",
    "projet": "Altitude projet",
    "partial": "Distances partielles TN",
    "pk": "Distance cumulées",
    "depth": "Profondeur",
    "slope": "Pente",
    "pipe": "Conduite en PEHD",
}
Y = {band: 216.0 - BAND * i for i, band in enumerate(LABELS)}

# number, PK, TN, projet, depth (invented): 10 m between points 4 and 5
ROWS = [
    (1, 0.0, 100.00, 99.00, 1.00),
    (2, 30.0, 101.00, 99.90, 1.10),
    (3, 70.0, 102.00, 100.70, 1.30),
    (4, 100.0, 101.50, 100.40, 1.10),
    (5, 110.0, 101.00, 100.00, 1.00),
    (6, 150.0, 100.00, 99.00, 1.00),
]
# The same, 4 times: 24 points, 190 m apart
LONG = [(n + 6 * k, pk + 190 * k, *z) for k in range(4) for n, pk, *z in ROWS]


def flat(x, y, text, size=8.0):
    return pi.Text(x, y, 1.0, 0.0, size, text)


def upright(x, y, text, size=8.0):
    return pi.Text(x, y, 0.0, 1.0, size, text)


def make_sheet(
    rows,
    no="01-01",
    ends=("OSD-1", "N9"),
    plan="PL-99",
    pipe="ADDUCTION PEHD DE 160 PN 16",
    blank=(),
    partials=None,
    shown_pk=None,
    extra=(),
):
    """Texts of a sheet. `blank` = {(number, band)} not printed; `partials` = other printed
    distances {number: value or None}; `shown_pk` = wrong printed PK {number: value}."""
    out = [flat(60, Y[b], label, 14) for b, label in LABELS.items()]
    out += [flat(90, 700, "Ventouse", 7), flat(90, 680, "Vidange", 7), flat(60, 800, plan, 20)]
    out += [flat(500, 500, f"Planche N° :{no}"), flat(400, 480, f"A partir du  {ends[0]}")]
    out += [flat(600, 480, f"Vers {ends[1]}"), flat(600, Y["pipe"], pipe, 14)]
    x = {r[0]: X0 + (r[1] - rows[0][1]) * PT_PER_M for r in rows}
    for b, col in (("number", 0), ("tn", 2), ("projet", 3), ("pk", 1), ("depth", 4)):
        for r in rows:
            if (r[0], b) in blank:
                continue
            if b == "number":
                out.append(flat(x[r[0]] - 2.2 * len(str(r[0])), Y[b] + 2, str(r[0])))
            else:
                value = (shown_pk or {}).get(r[0], r[1]) if b == "pk" else r[col]
                out.append(upright(x[r[0]] + 2.9, Y[b] - 6, f"{value:.2f}"))
    for a, b in zip(rows, rows[1:], strict=False):
        value = (partials or {}).get(b[0], b[1] - a[1])
        if value is not None:
            out.append(flat((x[a[0]] + x[b[0]]) / 2 - 8, Y["partial"] + 2, f"{value:.2f}"))
    return out + list(extra)


def run(*pages):
    return pi.import_texts(pages, "essai (1).pdf")


def rows_of(result):
    return list(csv.DictReader(io.StringIO(result.csv_text)))


def test_clean_sheet_in_any_text_order():
    texts = make_sheet(ROWS)
    for order in (texts, texts[::-1]):
        (r,) = run(order)
        points = parse_profile(r.csv_text).points
        assert [(p.point, p.pk_m, p.tn_m, p.projet_m, p.depth_m) for p in points] == ROWS
        m = r.meta
        assert r.name == "essai_1" and r.status == pi.OK and m["flags"] == []
        assert (m["title"], m["plan"]) == ("ADDUCTION PEHD DE 160 PN 16", "PL-99")
        assert (m["from"], m["to"], m["DE_mm"], m["PN_bar"]) == ("OSD-1", "N9", 160, 16)
        assert (m["length_m"], m["sheets"], m["sheets_announced"]) == (150.0, 1, 1)
        c = m["counts"]
        assert c["intervals"] == c["partials_checked"] == c["drawing_checked"] == 5
        assert m["equipment"] == []  # the legend is not equipment


def test_two_sheets_share_a_point():
    later = [(6, 150.0, 100.0, 99.0, 1.0), (7, 190.0, 99.0, 97.8, 1.2), (8, 220.0, 98.0, 97.0, 1.0)]
    (r,) = run(make_sheet(ROWS, "01-02"), make_sheet(later, "02-02"))
    assert r.status == pi.OK and len(rows_of(r)) == 8
    assert r.meta["counts"]["joints_checked"] == 1 and r.meta["length_m"] == 220.0
    # The shared point printed with another level on the second sheet
    later[0] = (6, 150.0, 100.5, 99.5, 1.0)
    (r,) = run(make_sheet(ROWS, "01-02"), make_sheet(later, "02-02"))
    assert r.status == pi.TO_CHECK and r.meta["counts"]["joint_errors"] == 1
    assert "valeurs différentes pages 1 et 2" in rows_of(r)[5]["source_note"]


def test_restart_gives_two_profiles():
    results = run(make_sheet(ROWS), make_sheet(ROWS, ends=("OSS-2", "N'4"), plan="PL-99_AN-01"))
    assert [r.name for r in results] == [
        "essai_1_01_PL-99_OSD-1_N9",
        "essai_1_02_PL-99_AN-01_OSS-2_Np4",
    ]
    assert all(len(rows_of(r)) == 6 and r.status == pi.OK for r in results)


def test_missing_sheets_are_told_in_the_csv():
    far = [(n + 20, pk + 900, *z) for n, pk, *z in ROWS]
    (r,) = run(make_sheet(ROWS, "01-05"), make_sheet(far, "04-05"))
    assert r.status == pi.INCOMPLETE
    assert "2 planches lues sur 5 annoncées" in r.meta["flags"]
    assert any("raccord" in f for f in r.meta["flags"])
    assert "profil incomplet" in rows_of(r)[-1]["source_note"]
    # A sheet with its bands but no value
    empty = [t for t in make_sheet(ROWS, "02-02") if not (t.x > 200 and t.y < 230)]
    (r,) = run(make_sheet(ROWS, "01-02"), empty)
    assert r.status == pi.INCOMPLETE and len(rows_of(r)) == 6
    assert "page 2 : planche sans valeurs lisibles" in r.meta["flags"]


@pytest.mark.parametrize("wrong", [10.0, 140.0])  # before the previous PK, or after it
def test_wrong_pk_is_corrected_and_flagged(wrong):
    (r,) = run(make_sheet(ROWS, shown_pk={5: wrong}))
    row = rows_of(r)[4]
    assert row["pk_m"] == "110.00"  # 100 + 10
    assert (
        f"PK imprimé {wrong:.2f} incohérent, corrigé 110.00 = point 4 + 10.00" in row["source_note"]
    )
    assert r.status == pi.TO_CHECK and r.meta["counts"]["pk_corrected"] == 1
    assert all(not x["source_note"] for x in rows_of(r) if x["point"] != "5")


def test_wrong_pk_without_proof_is_not_corrected():
    # No partial distance: the point in disorder is left out
    (r,) = run(make_sheet(LONG, shown_pk={5: 90.0}, partials={5: None, 6: None}))
    assert [x["point"] for x in rows_of(r)] == [str(n) for n in range(1, 25) if n != 5]
    assert r.meta["counts"]["dropped"] == 1 and "ordre incohérent" in r.meta["dropped"][0]
    # Wrong partial distance, right PK: flagged, the PK is kept
    (r,) = run(make_sheet(ROWS, partials={5: 17.0}))
    assert rows_of(r)[4]["pk_m"] == "110.00"
    assert "distance partielle imprimée 17.00 m" in rows_of(r)[4]["source_note"]
    assert r.meta["counts"]["partial_errors"] == 1 and r.meta["counts"]["pk_corrected"] == 0


def test_wrong_pk_and_partial_show_on_the_drawing():
    # Point 5 and its partial distances agree on PK 120, but it is drawn at 110
    (r,) = run(make_sheet(ROWS, shown_pk={5: 120.0}, partials={5: 20.0, 6: 30.0}))
    assert r.meta["counts"]["drawing_errors"] == 2  # both sides of the point
    assert "distance mesurée sur le dessin 10.0 m" in rows_of(r)[4]["source_note"]


def test_partial_distance_over_two_intervals():
    (r,) = run(make_sheet(ROWS, partials={4: None, 5: 40.0}))  # 70 -> 110, point 4 added later
    c = r.meta["counts"]
    assert r.status == pi.OK and c["partials_over_two_intervals"] == 1
    assert c["partials_checked"] == 5 and c["partial_errors"] == 0


def test_values_not_printed_are_deduced_and_flagged():
    rows = [*ROWS[:4], (5, 110.0, 101.0, 100.12, 0.88), ROWS[5]]  # line 100.40 -> 99.00: 100.12
    blank = {(5, "projet"), (1, "depth"), (3, "number")}
    (r,) = run(make_sheet(rows, blank=blank))
    out = rows_of(r)
    assert [x["point"] for x in out] == list("123456")
    assert out[4]["projet_m_ngt"] == "100.12"  # 101.00 - 0.88
    assert out[4]["source_note"] == "projet non imprimé, déduit = TN - profondeur"
    assert out[0]["profondeur_m"] == "1.00" and "déduite" in out[0]["source_note"]
    assert "numéro non imprimé" in out[2]["source_note"]
    assert r.status == pi.TO_CHECK and r.meta["counts"]["projet_off_line"] == 0
    # 101.00 - 1.00 = 100.00 is 0.12 m below the line
    (r,) = run(make_sheet(ROWS, blank={(5, "projet")}))
    assert "hors de la droite" in rows_of(r)[4]["source_note"]


def test_uncertain_points_are_left_out_and_counted():
    (r,) = run(make_sheet(LONG, blank={(4, "tn")}))
    assert "4" not in [x["point"] for x in rows_of(r)]
    assert r.meta["points_printed"] == 24 and r.status == pi.TO_CHECK
    assert len(r.meta["dropped"]) == 1  # the column and its number count once
    # Two numbers in a row are not printed
    (r,) = run(make_sheet(LONG, blank={(7, "number"), (8, "number")}))
    assert len(rows_of(r)) == 22 and r.meta["counts"]["dropped"] == 2
    # Below the share of points asked by the config: no profile
    (r,) = run(make_sheet(ROWS, blank={(2, "tn"), (4, "tn")}))
    assert r.status == pi.REJECTED and r.csv_text is None
    (r,) = run(make_sheet(ROWS[:4]))
    assert r.status == pi.REJECTED and r.csv_text is None  # 4 points


def test_wrong_depth_is_flagged():
    rows = [*ROWS[:2], (3, 70.0, 102.0, 100.7, 1.8), *ROWS[3:]]
    (r,) = run(make_sheet(rows))
    assert rows_of(r)[2]["source_note"] == "ATTENTION profondeur incohérente"
    assert r.meta["counts"]["depth_errors"] == 1 and r.status == pi.TO_CHECK


def test_equipment_and_structures():
    # The word stands 13.6 pt on the left of its line: point 3, PK 70
    x = X0 + 70 * PT_PER_M - 13.6 + 0.36 * 13
    extra = [upright(x, 400, "Ventouse", 13), upright(X0 + 4, 238, "OSD-1 Départ", 14)]
    extra += [
        flat(300, 650, "OSD-1"),
        flat(400, 650, "OSS 7"),
        upright(X0, 238, "PC : 90.00 m", 14),
    ]
    (r,) = run(make_sheet(ROWS, extra=extra))
    (e,) = r.meta["equipment"]
    assert (e["name"], e["nearest_point"]) == ("Ventouse", 3)
    assert e["pk_approx_m"] == pytest.approx(70.0, abs=0.1)
    assert [(s["name"], s["nearest_point"]) for s in r.meta["structures"]] == [
        ("OSD-1", 1),
        ("OSS-7", None),  # on the plan view only: no PK
    ]


def test_several_pipes_on_one_profile():
    extra = [flat(300, Y["pipe"], "DISTRIBUTION PEHD DE 90 PN 10", 14)]
    (r,) = run(make_sheet(ROWS, extra=extra))
    assert r.meta["DE_mm"] is None and r.meta["PN_bar"] is None
    assert [(p["DE_mm"], p["PN_bar"]) for p in r.meta["pipes"]] == [(160, 16), (90, 10)]
    assert any("plusieurs DE/PN" in f for f in r.meta["flags"])


def test_no_text_and_no_profile():
    (r,) = run([], [])
    assert r.status == "PDF scanné, sans texte : OCR nécessaire" and r.csv_text is None
    (r,) = run([flat(100, 100, "Page de garde")])
    assert r.status == pi.NO_BANDS and r.csv_text is None


def test_align():
    assert pi.align([0, 10, 20], [1, 21], 8) == [(0, 0), (2, 1)]
    assert pi.align([0, 5], [4, 9], 8) == [(0, 0), (1, 1)]  # order kept: not 5 with 4
    assert pi.align([0], [9], 8) == []


# --------------------------------------------------------------------------- #
# Files and command
# --------------------------------------------------------------------------- #


def write_pdf(path, pages):
    """Minimal PDF with positioned texts."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    kids = []
    for texts in pages:
        ops = []
        for t in texts:
            s = t.text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            m = f"{t.ux:.5f} {t.uy:.5f} {-t.uy:.5f} {t.ux:.5f} {t.x:.3f} {t.y:.3f}"
            ops.append(f"BT /F1 {t.size} Tf {m} Tm ({s}) Tj ET")
        data = "\n".join(ops).encode("cp1252")
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(data), data))
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1191 842] /Contents %d 0 R "
            b"/Resources << /Font << /F1 3 0 R >> >> >>" % len(objects)
        )
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(kids))
    out, offsets = b"%PDF-1.4\n", []
    for n, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    path.write_bytes(out + b"startxref\n%d\n%%%%EOF\n" % xref)


def test_command_on_a_folder(tmp_path, capsys, caplog):
    folder = tmp_path / "pl"
    folder.mkdir()
    write_pdf(folder / "plan (1).pdf", [make_sheet(ROWS)])
    write_pdf(folder / "plan_1.pdf", [make_sheet(ROWS[:5])])  # same output name
    write_pdf(folder / "scan.pdf", [[]])
    (folder / "bad.pdf").write_bytes(b"not a pdf")
    out = tmp_path / "profiles"
    out.mkdir()
    (out / "mine.csv").write_text("kept", encoding="utf-8")
    for _ in range(2):  # a second run replaces its own files
        assert main(["import-pl", str(folder)]) == 0
        assert sorted(p.name for p in out.iterdir()) == [
            "bad.meta.json",
            "mine.csv",
            "plan_1-2.csv",
            "plan_1-2.meta.json",
            "plan_1.csv",
            "plan_1.meta.json",
            "scan.meta.json",
        ]
    points = load_profile(out / "plan_1.csv").points
    assert [(p.point, p.pk_m, p.tn_m, p.projet_m, p.depth_m) for p in points] == ROWS
    assert len(load_profile(out / "plan_1-2.csv").points) == 5
    meta = json.loads((out / "plan_1-2.meta.json").read_text(encoding="utf-8"))
    assert meta["source_pdf"] == "plan_1.pdf" and meta["csv"] == "plan_1-2.csv"
    text = capsys.readouterr().out
    assert "NOT FOR CONSTRUCTION" in text and pi.SCANNED in text and pi.FAILED in text
    assert "6/6" in text and "150.00 m" in text and "160/16" in text
    assert "bad.pdf" in caplog.text
    # The drawing is replaced by a scan: its former profile must not stay
    write_pdf(folder / "plan (1).pdf", [[]])
    assert main(["import-pl", str(folder)]) == 0
    assert sorted(p.name for p in out.glob("*.csv")) == ["mine.csv", "plan_1-2.csv"]


def test_command_without_folder(tmp_path):
    assert main(["import-pl", str(tmp_path / "absent")]) == 2


# --------------------------------------------------------------------------- #
# Real drawing (private data, not on GitHub)
# --------------------------------------------------------------------------- #


def test_real_pl07_gives_the_reference_profile():
    pdf = REAL / "pl_pdf" / "PL-07_11-08-2025_1.pdf"
    reference = REAL / "zaghdoud_pl07_profile.csv"
    if not (pdf.is_file() and reference.is_file()):
        pytest.skip("private data absent")
    (r,) = pi.import_pdf(pdf)
    got, expected = parse_profile(r.csv_text).points, load_profile(reference).points
    assert len(got) == 235
    assert [p.model_copy(update={"note": ""}) for p in got] == [
        p.model_copy(update={"note": ""}) for p in expected
    ]
    # Only the wording of the correction differs
    assert [p.point for p in got if p.note] == [p.point for p in expected if p.note]
    p125 = next(p for p in got if p.point == 125)
    assert p125.pk_m == 3302 and "corrigé 3302.00" in p125.note
    c = r.meta["counts"]
    assert c["pk_corrected"] == 1 and c["dropped"] == 0
    assert c["intervals"] == c["partials_checked"] == c["drawing_checked"] == 234
    assert c["partial_errors"] == c["drawing_errors"] == c["depth_errors"] == 0
    assert (r.meta["DE_mm"], r.meta["PN_bar"], r.meta["sheets"]) == (160, 16, 20)


def test_real_scan_needs_ocr():
    pdf = REAL / "pl_pdf" / "PL-07_1.pdf"
    if not pdf.is_file():
        pytest.skip("private data absent")
    (r,) = pi.import_pdf(pdf)
    assert r.status == pi.SCANNED and r.csv_text is None


# --------------------------------------------------------------------------- #
# AutoCAD "guitare" plots: page shown rotated, the PK runs down the page height,
# one PDF per "Feuille n° k/n" (values invented).
# --------------------------------------------------------------------------- #
ROW_X = {"number": 931.0, "tn": 898.8, "projet": 870.7, "depth": 848.2, "pk": 817.4}
LABEL_X = {
    "Numéro de profils": 933.1, "Altitudes TN": 905.0, "Altitudes Projet": 877.0,
    "Ecarts Projet - TN": 851.8, "Abcisses": 825.2, "Distances partielles": 798.6,
    "Pentes et rampes": 773.2, "Conduite": 722.6,
}  # fmt: skip
# number, PK, TN, projet, printed ecart: point 2 prints 1.30 for TN - projet = 1.10
AC_ROWS = [
    (1, 0.00, 100.00, 98.80, 1.20),
    (2, 25.00, 100.50, 99.40, 1.30),
    (3, 60.00, 101.20, 100.00, 1.20),
    (4, 90.00, 100.90, 99.70, 1.20),
    (5, 130.00, 101.60, 100.40, 1.20),
    (6, 170.00, 102.30, 101.10, 1.20),
    (7, 200.00, 102.10, 100.90, 1.20),
    (8, 240.00, 102.80, 101.60, 1.20),
]


def across(x, y, text, size=6.0):  # read left to right once the page is turned
    return pi.Text(x, y, 0.0, -1.0, size, text)


def autocad_sheet(rows, feuille, labels=()):
    y = {r[0]: 3100.0 - (r[1] - rows[0][1]) * PT_PER_M for r in rows}
    out = [across(x, 3309.7, label) for label, x in LABEL_X.items()]
    out += [across(1025.5, 3313.1, "Profil n°: PL_9", 8)]
    out += [across(1064.5, 3313.3, f"Feuille n°: {feuille}", 8)]
    out += [across(722.2, 2900.0, "PEHD _ DE _ 160 _PN_20"), across(721.6, 2800.0, "refoulement")]
    out += [across(1308.4, 2648.2, "Ouvrage de ventouse")]  # plan view: no PK, ignored
    for n, pk, tn, projet, ecart in rows:
        out.append(pi.Text(ROW_X["number"], y[n], 1.0, 0.0, 5.0, f"P{n:02d}"))
        for band, v in (("tn", tn), ("projet", projet), ("depth", ecart), ("pk", pk)):
            out.append(pi.Text(ROW_X[band], y[n], 1.0, 0.0, 5.0, f"{v:.2f}"))
    for a, b in zip(rows, rows[1:], strict=False):
        out.append(across(800.6, (y[a[0]] + y[b[0]]) / 2 + 5, f"{b[1] - a[1]:.2f}", 5.0))
    out += [pi.Text(957.6, y[n] + 4.0, 1.0, 0.0, 6.0, text) for n, text in labels]
    return out


def test_autocad_sheets_of_two_pdfs_are_one_profile(tmp_path):
    folder, out = tmp_path / "pdf", tmp_path / "profiles"
    folder.mkdir()
    second = autocad_sheet(AC_ROWS[4:], "2/2", [(6, "ouvrage de ventouse projeté")])
    first = autocad_sheet(AC_ROWS[:5], "1/2", [(1, "raccordemnent sur SR"), (3, "coude 1/4")])
    write_pdf(folder / "b.pdf", [second])
    write_pdf(folder / "a.pdf", [first])
    assert main(["import-pl", str(folder), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["PL_9.csv", "PL_9.meta.json"]
    rows = list(csv.DictReader(io.StringIO((out / "PL_9.csv").read_text(encoding="utf-8"))))
    assert [int(r["point"]) for r in rows] == list(range(1, 9))  # P05 shared, kept once
    assert [float(r["projet_m_ngt"]) for r in rows] == [r[3] for r in AC_ROWS]
    assert float(rows[7]["pk_m"]) == 240.0 and "incohérente" in rows[1]["source_note"]
    meta = json.loads((out / "PL_9.meta.json").read_text(encoding="utf-8"))
    assert meta["source_pdfs"] == ["a.pdf", "b.pdf"] and meta["layout"] == pi.AUTOCAD
    assert (meta["DE_mm"], meta["PN_bar"], meta["usage"]) == (160.0, 20.0, "refoulement")
    assert meta["title"] == "PEHD DE 160 PN 20" and meta["sheets"] == meta["sheets_announced"] == 2
    assert meta["counts"]["joints_checked"] == 1 and meta["counts"]["joint_errors"] == 0
    assert [(e["name"], e["nearest_point"]) for e in meta["equipment"]] == [("Ventouse", 6)]
    assert [(e["name"], e["nearest_point"]) for e in meta["structures"]] == [
        ("Raccordement", 1), ("Coude 1/4", 3)
    ]  # fmt: skip
    # A second run replaces the joined profile (its sources are in source_pdfs)
    assert main(["import-pl", str(folder), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["PL_9.csv", "PL_9.meta.json"]


def arrow(y, x_low, head_down):
    """Vidange (head down) or ventouse (head up) drawn above the column at y (page coordinates:
    x = height once the page is turned)."""
    stem = pi.Shape((0.0, 0.0, 1.0), ((x_low + 8, y - 1), (x_low + 20, y - 1), (x_low + 20, y + 1),
                                      (x_low + 8, y + 1), (x_low + 8, y - 1), (x_low + 20, y + 1)))
    tip, base = (x_low, x_low + 8) if head_down else (x_low + 28, x_low + 20)
    head = pi.Shape((0.0, 0.0, 1.0), ((tip, y), (base, y - 4), (base, y + 4)))
    hatch = pi.Shape((1.0, 0.0, 0.0), tuple((x_low + 9, y + k) for k in range(6)))  # plan, no head
    return [stem, head, hatch]


def test_autocad_symbols_kind_ends_and_slope_rule():
    y3 = 3100.0 - 60.0 * PT_PER_M  # column of point 3
    extra = [across(773.2, 3000.0, "RAMPE  L = 60.00 m  P = 0.20  %"),
             across(767.4, 2900.0, "P = -0.40  %")]  # fmt: skip
    page = autocad_sheet(AC_ROWS, "1/1", [(1, "raccordemnent sur SR amont"),
                                          (8, "raccordement sur Ouvrage de ventouse existante")])
    shapes = [*arrow(y3, 980.0, True), *arrow(y3 - 30 * PT_PER_M, 980.0, False)]  # P3, P4
    shapes += arrow(y3 - 15 * PT_PER_M, 980.0, True)  # between two columns: not read
    shapes += arrow(y3, 1400.0, True)  # plan view: far above the profile
    (r,) = pi.import_texts([page + extra], "x.pdf", shapes=[shapes])
    m = r.meta
    assert [(e["name"], e["nearest_point"], e["label"]) for e in m["equipment"]] == [
        ("Vidange", 3, "symbole vidange (flèche dessinée)"),
        ("Ventouse", 4, "symbole ventouse (flèche dessinée)"),
    ]  # fmt: skip
    assert (m["kind"], m["from"]) == ("refoulement", "SR amont")
    assert m["to"] == "Ouvrage de ventouse existante"
    assert m["slope_rule_pct"] == {"rising": 0.2, "falling": 0.4}
    # without shapes (a Covadis drawing, or a plot read as text only): no symbol
    (r,) = pi.import_texts([page], "x.pdf")
    assert r.meta["equipment"] == [] and "slope_rule_pct" not in r.meta
