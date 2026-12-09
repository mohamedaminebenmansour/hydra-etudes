"""M10 outputs (spec_M10 §8): sheets of the DXF, workbook, note, JSON, CLI. Synthetic profiles."""

import json
import re
import stat
from pathlib import Path

import docx
import ezdxf
import openpyxl
import pytest

from hydra_etudes.__main__ import main
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import drawing
from hydra_etudes.m10_reseau.bundle import failures, number, substituted, verdict
from hydra_etudes.m10_reseau.note import annex_groups
from hydra_etudes.m10_reseau.outputs import folder_name, run_outputs
from hydra_etudes.trace import step

CFG = load_config("network_outputs")
DCFG = CFG["drawing"]
REAL = Path(__file__).resolve().parents[1] / "data" / "real" / "zaghdoud_pl07_profile.csv"
HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"


def _levels():
    """31 points every 30 m: down to PK 450 (2 %), up to the end (4 %), ground 1.10 m above."""
    return [(i + 1, 30.0 * i, 109.0 - 0.6 * i if i <= 15 else 100.0 + 1.2 * (i - 15))
            for i in range(31)]  # fmt: skip


def _csv(notes=None):
    notes = notes or {}
    return HEADER + "".join(
        f"{n},{pk:.2f},{z + 1.1:.2f},{z:.2f},1.10,{notes.get(n, '')}\n" for n, pk, z in _levels()
    )


META = {
    "status": "incomplet", "flags": ["2 planches lues sur 3 annoncées"], "plan": "PL-99",
    "title": "ADDUCTION PEHD DE 110 PN 16", "from": "OSD-1", "to": "OSS-2", "DE_mm": 110.0,
    "PN_bar": 16.0,
    "equipment": [
        {"name": "Vidange", "pk_approx_m": 450.0, "nearest_point": 16},
        {"name": "Ventouse", "pk_approx_m": 700.0, "nearest_point": 24},
    ],
    "structures": [{"name": "OSS-5", "label": "OSS-5 Départ", "pk_approx_m": 450.2}],
}  # fmt: skip


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    src = tmp_path_factory.mktemp("in")
    path = src / "essai_01.csv"
    path.write_text(_csv({5: "PK imprimé 12 corrigé 120"}), encoding="utf-8")
    path.with_name("essai_01.meta.json").write_text(json.dumps(META), encoding="utf-8")
    # last point at 118 m, H0 = 130 m: the surge of an instantaneous closure breaks the column
    return run_outputs(path, tmp_path_factory.mktemp("out"), {"H0_m_ngt": 122}, date="2026-12-04")


@pytest.fixture(scope="module")
def dxf(out):
    return ezdxf.readfile(out.files["drawing"])


def _texts(doc, sheet=None):
    w = DCFG["paper"][0]
    pitch = w + DCFG["sheet_gap"]
    return [t for t in doc.modelspace().query("TEXT")
            if sheet is None or sheet * pitch <= t.dxf.insert.x <= sheet * pitch + w]  # fmt: skip


def test_verdict_of_a_part_of_a_pipe_and_of_two_classes(tmp_path):
    """Nothing fails on the part that was read: the verdict still says that a part is missing. Two
    PN on the drawing: the failed checks of the envelope are named."""
    path = tmp_path / "part.csv"
    path.write_text(_csv(), encoding="utf-8")
    meta = path.with_name("part.meta.json")
    meta.write_text(json.dumps(META), encoding="utf-8")
    b = run_outputs(path, tmp_path, {"H0_m_ngt": 150}).bundle
    assert not b.failed
    assert verdict(b).startswith("Toutes les vérifications") and "INCOMPLET" in verdict(b)

    pipes = [{"DE_mm": 110.0, "PN_bar": 10.0}, {"DE_mm": 110.0, "PN_bar": 16.0}]
    two = META | {"status": "ok", "DE_mm": None, "PN_bar": None, "pipes": pipes}
    meta.write_text(json.dumps(two), encoding="utf-8")
    # end at 118 m, H0 = 133 m, Q = 6 L/s, L = 900 m. dH = 6.42 m in PN 10 (Di 96.8 mm) -> 8.58 m;
    # 9.13 m in PN 16 (Di 90.0 mm) -> 5.87 m, limit 10 m: both fail, each is named. Depth 1.10 =
    # cover 1.00 + DE 0.11: projet = bottom of the pipe, axis Di/2 higher: 8.58 - 0.048 = 8.53,
    # 5.87 - 0.045 = 5.82
    out = run_outputs(path, tmp_path, {"H0_m_ngt": 133, "Q_l_s": 6})
    texts = [t for t in failures(out.bundle) if t.startswith("Pression de service")]
    assert "8.53" in texts[0] and "5.82" in texts[1]
    assert len(texts) == 2 and "enveloppe" not in texts[0] and "enveloppe" in texts[1]
    assert "INCOMPLET" not in verdict(out.bundle)
    names = openpyxl.load_workbook(out.files["workbook"]).sheetnames
    assert {"Profil_NOM", "Profil_NOM_ENV"} <= set(names)


# Sheets and reference levels ------------------------------------------------------------


def test_sheets_hand():
    # 900 m, points every 30 m, at most 314 m per sheet: 300 m (10 intervals) -> 3 sheets
    pts = _levels()
    pk, z = [p[1] for p in pts], [p[2] for p in pts]
    sheets = drawing.plan_sheets(pk, z, [v + 1.1 for v in z], 12.0, DCFG)
    assert [(s.pk_start, s.pk_end) for s in sheets] == [(0, 300), (300, 600), (600, 900)]
    # 0-300: 103.0 to 110.1 -> PC 100 holds it (100.6 <= z, ground <= 111.7)
    assert [r.pc for r in sheets[0].runs] == [100.0]
    # 300-600: lowest pipe level 100.0 < 100 + 0.6 -> PC 95 (ground <= 106.7), up to PK 570
    # (ground 104.8 + 1.1 = 105.9); PK 600: 107.1 -> PC 100
    assert [(r.pk_start, r.pc) for r in sheets[1].runs] == [(300, 95.0), (570, 100.0)]


def test_balanced_sheets():
    # 660 m with 30 m points: 2 sheets are not enough (628 m); 3 sheets of 240 + 240 + 180
    pk = [30.0 * i for i in range(23)]
    sheets = drawing.plan_sheets(pk, [10.0] * 23, [11.0] * 23, 12.0, DCFG)
    assert [s.pk_end - s.pk_start for s in sheets] == [240, 240, 180]


@pytest.mark.parametrize("end", [60.0, 160.0])
def test_steep_and_long_interval_stays_in_the_frame(end):
    # one interval of 1000 m that rises 50 or 150 m: cut in sheets and runs, never clipped
    pk, z, tn = [0.0, 1000.0, 1030.0], [10.0, end, end], [11.0, end + 1, end + 1]
    sheets = drawing.plan_sheets(pk, z, tn, 12.0, DCFG)
    assert sheets[0].pk_start == 0 and sheets[-1].pk_end == 1030
    runs = [r for s in sheets for r in s.runs]
    for s in sheets:
        assert s.pk_end - s.pk_start <= DCFG["sheet_length_m"] + 1e-6
    for a, b in zip(runs, runs[1:], strict=False):
        assert a.pk_end == b.pk_start
    for r in runs:
        for x in (r.pk_start, r.pk_end):
            low, high = drawing.level_at(pk, z, x), drawing.level_at(pk, tn, x)
            assert r.pc <= low and high <= r.pc + 12.0
            assert r.pc == int(r.pc)


def test_spread():
    assert drawing.spread([0, 10, 20], 3, -5, 30) == [0, 10, 20]
    # 10, 11, 12 -> 3 apart, centred on 11
    assert drawing.spread([10, 11, 12], 3, 0, 30) == pytest.approx([8, 11, 14])
    assert drawing.spread([29, 30], 3, 0, 30) == pytest.approx([27, 30])


# DXF --------------------------------------------------------------------------------------


def test_dxf_sheets_bands_and_notice(out, dxf):
    assert out.n_sheets == 3 and not dxf.audit().errors
    names = [n for n in dxf.layouts.names_in_taborder() if n != "Model"]
    assert names == ["Planche 01", "Planche 02", "Planche 03"]
    assert all(len(dxf.layouts.get(n).query("VIEWPORT")) >= 1 for n in names)
    for n in range(3):
        texts = [t.dxf.text for t in _texts(dxf, n)]
        for band in DCFG["bands"]:
            assert any(t.startswith(band["label"]) for t in texts), band["key"]
        joined = " ".join(texts)
        assert CFG["notice"] in texts and "PROTOTYPE" in texts and "LEGENDE" in texts
        assert f"Planche N° : {n + 1:02d}-03" in joined and "PC : " in joined
        assert "A partir du OSD-1" in texts and "Vers OSS-2" in texts
        assert "PROFIL INCOMPLET" in joined and "NON SATISFAITE(S)" in joined
        assert "fermeture minimal" in joined and "valeur DEMO" in joined
        assert "Maître d'ouvrage : [à compléter]" in texts
    assert {e.dxf.layer for e in dxf.modelspace()} <= set(DCFG["layers"])


def test_dxf_scales_and_symbols(out, dxf):
    """1 m = 1 unit along the pipe, 10 units in level; each equipment is drawn once."""
    lay = drawing.layout(DCFG)
    first = next(e for e in dxf.modelspace().query("LWPOLYLINE") if e.dxf.layer == "PROJET")
    (x0, y0, *_), (x1, y1, *_) = first[0], first[1]
    assert (x1 - x0, y1 - y0) == pytest.approx((30.0, -6.0), abs=1e-6)  # 30 m, -0.60 m
    assert (x0, y0) == pytest.approx((lay.x_first, lay.y_bands + 90.0))  # 109 - PC 100
    drawn = [
        (b.dxf.name, b.dxf.layer)
        for b in dxf.modelspace().query("INSERT")
        if b.dxf.layer.startswith("EQUIPEMENT") and lay.x_data < b.dxf.insert.x % 460
    ]
    # the low point is on the plan and proposed, with an OSS; the ventouse is on the plan only;
    # the pipe rises to its end at OSS-2 (no ventouse, no free surface): ventouse proposed there
    assert sorted(drawn) == sorted([
        ("SYM_OSD", "EQUIPEMENT_PLAN"), ("SYM_OSS", "EQUIPEMENT_PLAN"),
        ("SYM_OSS", "EQUIPEMENT_PLAN"), ("SYM_VIDANGE", "EQUIPEMENT_PLAN"),
        ("SYM_VENTOUSE", "EQUIPEMENT_PLAN"), ("SYM_VENTOUSE", "EQUIPEMENT_PROPOSE"),
    ])  # fmt: skip
    texts = [t.dxf.text for t in _texts(dxf)]
    assert "Vidange (plan et proposition)" in texts and "Ventouse (plan)" in texts
    assert "5*" in texts  # corrected PK
    assert any("PENTE (partie)" in t and "L = 450.00 m" in t for t in texts)


def test_dxf_texts_stay_on_their_sheet(dxf):
    w, h = DCFG["paper"]
    pitch, font = w + DCFG["sheet_gap"], DCFG["text"]["font"]
    checked = 0
    for t in _texts(dxf):
        if t.dxf.layer == "FILIGRANE":
            continue
        align, point, _ = t.get_placement()
        length = drawing.text_width(t.dxf.text, t.dxf.height, font)
        before = {"LEFT": 0.0, "CENTER": 0.5, "RIGHT": 1.0}[align.name.split("_")[-1]] * length
        x, y = point.x % pitch, point.y
        start, room = (y, h) if t.dxf.rotation == 90 else (x, w)
        assert 0 <= start - before and start - before + length <= room, t.dxf.text
        checked += 1
    assert checked > 300


# Note ---------------------------------------------------------------------------------------


def _docx_text(path):
    d = docx.Document(str(path))
    cells = [
        "".join(t.text or "" for t in tc.iter(docx.oxml.ns.qn("w:t")))
        for tc in d.element.body.iter(docx.oxml.ns.qn("w:tc"))
    ]
    return d, [p.text for p in d.paragraphs], cells


def _assert_ids(out):
    d, paragraphs, cells = _docx_text(out.files["note"])
    heads = {p.split(" — ")[0] for p in paragraphs}
    missing = [s.id for s in out.bundle.trace.steps if s.id not in heads and s.id not in set(cells)]
    assert missing == []
    return d, paragraphs, cells


def test_note(out):
    d, paragraphs, cells = _assert_ids(out)
    text = "\n".join(paragraphs)
    h1 = [p.text for p in d.paragraphs if p.style.name == "Heading 1"]
    assert h1[1:9] == [f"{n} {c['title']}" for n, c in enumerate(CFG["note"]["chapters"], 1)]
    assert "Autres calculs" not in h1
    assert "NON VÉRIFIÉ" in text and "temps de fermeture minimal à respecter" in text
    assert "valeur DEMO – à confirmer" in text and "PROFIL INCOMPLET" in text
    assert "prix DEMO" in text and CFG["notice"] in text and CFG["notice_en"] in text
    assert "PK imprimé 12 corrigé 120" in cells
    assert 'string="PROTOTYPE"' in d.sections[0].header._element.xml
    assert CFG["notice"] in d.sections[0].header.paragraphs[0].text
    # per-point steps are in the annex tables only
    assert "M10.HYD.NOM.H.P7" in cells and not any("M10.HYD.NOM.H.P7" in p for p in paragraphs)


def test_note_numbers():
    s = step("M10.X.P_dyn", "t", "P_dyn = H - z", {"H": 451.924, "z": 412.31},
             lambda H, z: H - z, "m", "r")  # fmt: skip
    assert substituted(s) == "P_dyn = 451.92 - 412.31"
    assert [number(s.value, "m"), number(0.0028612), number(10), number(9.81)] == [
        "39.61", "0.002861", "10", "9.81",
    ]  # fmt: skip
    main_steps, annex = annex_groups([s], [{"title": "A", "pattern": r"^M10\.X\."}])
    assert not main_steps and annex == [("A", [s])]


# Workbook, EPANET, JSON ------------------------------------------------------------------------


def test_workbook(out):
    wb = openpyxl.load_workbook(out.files["workbook"])
    assert wb.sheetnames == ["Synthèse", "Profil", "Paramètres", "Pentes", "Équipements",
                             "Coup de bélier", "Vérifications", "Quantités", "Hypothèses",
                             "Remarques"]  # fmt: skip
    for ws in wb:
        assert CFG["notice"] in [c.value for c in ws[1]], ws.title
        assert ws.oddHeader.center.text == CFG["notice"]
    p = wb["Profil"]
    assert p.max_row == 32 and p["J2"].value == "=G2-F2" and p["B3"].value == 30
    res = out.bundle.study.results[0].points[4]
    assert p["G6"].value - p["F6"].value == pytest.approx(res.P_dyn_m)
    assert wb["Paramètres"]["B2"].value - p["F6"].value == pytest.approx(res.P_stat_m)
    assert "corrigé" in p["H6"].value
    v = wb["Vérifications"]
    ko = [r[0].value for r in v.iter_rows(min_row=2) if r[6].value == "NON VÉRIFIÉ"]
    assert ko == [s.id for s in out.bundle.failed] and "M10.WH.NOM.check_cavitation" in ko
    q = wb["Quantités"]
    n = len(out.bundle.study.quantities.rows)
    assert q[f"E{n + 2}"].value == f"=SUM(E2:E{n + 1})" and "DEMO" in q["D1"].value
    summary = " ".join(str(c) for r in wb["Synthèse"].iter_rows(values_only=True) for c in r if c)
    assert "À CONFIRMER" in summary and "fermeture" in summary


def test_json_and_epanet(out):
    results = json.loads(out.files["results"].read_text(encoding="utf-8"))
    trace = json.loads(out.files["trace"].read_text(encoding="utf-8"))
    for data in (results, trace):
        assert CFG["notice"] in data["notice"] and "NOT FOR CONSTRUCTION" in data["notice"]
    assert results["n_sheets"] == 3 and "M10.WH.NOM.check_cavitation" in results["failed"]
    assert len(trace["steps"]) == len(out.bundle.trace)
    inp = out.files["epanet_NOM"].read_text(encoding="utf-8")
    assert out.files["epanet_NOM"].name == "essai_01_NOM.inp" and "NOT FOR CONSTRUCTION" in inp
    assert all(p.is_file() and p.parent == out.folder for p in out.files.values())


# CLI ----------------------------------------------------------------------------------------------


def test_folder_name():
    assert folder_name("zaghdoud_pl07_profile") == "reseau-zaghdoud-pl07"
    assert folder_name("PL-08_01_PL-08_BC2_N46") == "reseau-pl-08-01-pl-08-bc2-n46"


def test_cli_without_meta_and_file_open(tmp_path, capsys):
    path = tmp_path / "essai_profile.csv"
    path.write_text(_csv(), encoding="utf-8")
    root = tmp_path / "out"
    assert main(["reseau", str(path), "--out", str(root)]) == 0
    text = capsys.readouterr().out
    assert CFG["notice"] in text and "valeur DEMO" in text and "sans fichier meta.json" in text
    folder = root / "reseau-essai"
    doc = ezdxf.readfile(folder / "profil_en_long.dxf")
    assert "A partir du [non renseigné]" in [t.dxf.text for t in _texts(doc)]

    # workbook open in Excel: French message, no other file is changed
    book, note = folder / "etude_adduction.xlsx", folder / "note_adduction.docx"
    before = note.stat().st_mtime_ns
    book.chmod(stat.S_IREAD)
    try:
        assert main(["reseau", str(path), "--out", str(root)]) == 1
    finally:
        book.chmod(stat.S_IREAD | stat.S_IWRITE)
    err = capsys.readouterr().err
    assert "etude_adduction.xlsx est ouvert dans un autre programme" in err
    assert note.stat().st_mtime_ns == before


def test_cli_errors(tmp_path, capsys):
    assert main(["reseau", str(tmp_path / "absent.csv")]) == 2
    bad = tmp_path / "bad.csv"
    bad.write_text(HEADER + "1,0,10,9,1,\n2,abc,10,9,1,\n", encoding="utf-8")
    assert main(["reseau", str(bad), "--out", str(tmp_path / "o")]) == 1
    err = capsys.readouterr().err
    assert "introuvable" in err and "ligne 3 : pk_m non numérique" in err
    assert not (tmp_path / "o").exists()


# Real data (private: skipped without the files) -------------------------------------------------


@pytest.mark.skipif(not REAL.is_file(), reason="données privées absentes")
def test_real_pl07(tmp_path):
    out = run_outputs(REAL, tmp_path)
    assert out.folder.name == "reseau-zaghdoud-pl07"
    doc = ezdxf.readfile(out.files["drawing"])
    assert len(doc.layouts) - 1 == out.n_sheets and 17 <= out.n_sheets <= 23
    for n in range(out.n_sheets):
        texts = [t.dxf.text for t in _texts(doc, n)]
        assert all(any(t.startswith(b["label"]) for t in texts) for b in DCFG["bands"])
        assert CFG["notice"] in texts
        assert re.search(r"fermeture minimal à respecter : \d+ s", " ".join(texts))
    numbers = {t.dxf.text.rstrip("*") for t in _texts(doc)}
    assert {str(p.point) for p in out.bundle.study.profile.points} <= numbers
    _assert_ids(out)
