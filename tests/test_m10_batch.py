"""M10 batch: synthesis of several profiles, errors, likely duplicates. Synthetic profiles."""

import json
import stat
from pathlib import Path

import openpyxl
import pytest

from hydra_etudes.__main__ import main
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import batch

CFG = load_config("network_outputs")
BCFG = CFG["batch"]
REAL = Path(__file__).resolve().parents[1] / "data" / "real" / "profiles"
HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
OK, KO, NA = BCFG["ok"], BCFG["ko"], BCFG["not_available"]


def _csv(ground):
    """Points every 30 m, pipe 1.10 m under the ground."""
    return HEADER + "".join(
        f"{i + 1},{30 * i},{z:.2f},{z - 1.1:.2f},1.10,\n" for i, z in enumerate(ground)
    )


# 300 m down at 2 %, then 300 m up at 3 % (ground and pipe)
VALLEY = [110.0 - 0.6 * i if i <= 10 else 104.0 + 0.9 * (i - 10) for i in range(21)]
# the first 150 m of VALLEY (5 intervals), then another way, 60 m long
VARIANT = [*VALLEY[:6], 107.75, 108.33]
# climbs 45 m: above the DEMO head of 30 m at the start
HILL = [200.0 + 1.5 * i for i in range(31)]
ROUTE = [150.0 - 0.7 * i for i in range(11)]


def _meta(**given):
    return {"status": "ok", "flags": [], "DE_mm": 110.0, "PN_bar": 16.0, "equipment": [], **given}


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    folder = tmp_path_factory.mktemp("profiles")

    def put(name, text, meta=None):
        if text is not None:
            (folder / f"{name}.csv").write_text(text, encoding="utf-8")
        if meta:
            (folder / f"{name}.meta.json").write_text(json.dumps(meta), encoding="utf-8")

    put("a_valley", _csv(VALLEY), _meta(
        plan="P-1", source_pdf="v1.pdf", equipment=[{"name": "Vidange", "pk_approx_m": 300.0}],
        **{"from": "OSD 1", "to": "N1"}))  # fmt: skip
    put("b_broken", HEADER + "1,0,10,9,1,\n2,abc,10,9,1,\n",
        _meta(plan="P-9", source_pdf="v1.pdf"))  # fmt: skip
    put("c_variant", _csv(VARIANT), _meta(
        plan="P-1", source_pdf="v2.pdf", status="incomplet", flags=["1 planche lue sur 2"],
        **{"from": "X", "to": "Y"}))  # fmt: skip
    put("d_hill", _csv(HILL))  # no meta.json
    put("e_route", _csv(ROUTE), _meta(
        plan="p 1", source_pdf="v2.pdf", **{"from": "Z", "to": "n-1"}))  # fmt: skip
    put("f_scan", None, {"status": "PDF scanné", "source_pdf": "scan.pdf", "csv": None})
    put("g_meta", _csv(ROUTE[::-1]))
    (folder / "g_meta.meta.json").write_text("{ pas du json", encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def res(src, tmp_path_factory):
    seen = []
    out = batch.run_batch(
        src, tmp_path_factory.mktemp("out"), date="2026-12-04", on_row=lambda r: seen.append(r.name)
    )
    assert seen == [r.name for r in out.rows]
    return out


@pytest.fixture(scope="module")
def data(res):
    return json.loads(res.files["results"].read_text(encoding="utf-8"))


def _cells(data, name):
    return next(r["cells"] for r in data["rows"] if r["name"] == name)


# Errors -----------------------------------------------------------------------------------------


@pytest.mark.slow
def test_errors_do_not_stop_the_batch(res, data):
    assert {r.name: r.state for r in res.rows} == {
        "a_valley": "done", "b_broken": "error", "c_variant": "done", "d_hill": "done",
        "e_route": "done", "g_meta": "error", "f_scan": "unread",
    }  # fmt: skip
    assert data["counts"] == {"profiles": 6, "done": 4, "errors": 2, "unread": 1}
    broken = _cells(data, "b_broken")
    assert "ligne 3 : pk_m non numérique" in broken["summary"]
    assert (broken["state"], broken["plan"]) == (BCFG["states"]["error"], "P-9")
    assert broken["PN_ok"] is None and broken["length_m"] is None and broken["folder"] is None
    assert "JSONDecodeError" in _cells(data, "g_meta")["summary"]
    assert "scan.pdf" in _cells(data, "f_scan")["summary"]
    root = res.files["results"].parent
    for r in res.rows:
        assert (r.folder is not None) == (r.state == "done")
        if r.folder:
            assert (root / r.folder / CFG["files"]["drawing"]).is_file()


def test_unexpected_crash_and_same_folder(tmp_path, monkeypatch):
    src = tmp_path / "in"
    src.mkdir()
    for name in ("x 1", "x-1", "y"):  # 'x 1' and 'x-1' give the same folder
        (src / f"{name}.csv").write_text(_csv(ROUTE), encoding="utf-8")
    real_run = batch.run_outputs

    def crash(path, *args, **kw):
        if path.stem == "x 1":
            (tmp_path / "out" / "reseau-x-1").mkdir(parents=True)  # files of a previous run
            raise ZeroDivisionError("float division by zero")
        return real_run(path, *args, **kw)

    monkeypatch.setattr(batch, "run_outputs", crash)
    res = batch.run_batch(src, tmp_path / "out")
    first, second, third = res.rows
    assert "ZeroDivisionError" in first.summary and "ne pas les utiliser" in first.errors[-1]
    assert second.state == "error" and "x 1" in second.summary
    assert third.state == "done" and third.length_unique_m == 300


# Content of a row -------------------------------------------------------------------------------


def test_row_values(res, data):
    c = _cells(data, "a_valley")
    # PE100 SDR11 DE 110: pipe from 110 - 1.10 to 104 - 1.10; H0 DEMO = 110 + 30 m
    assert (c["length_m"], c["DE_mm"], c["PN_bar"]) == (600, 110, 16)
    assert c["z_max_m"] == pytest.approx(113 - 1.1) and c["z_min_m"] == pytest.approx(102.9)
    assert c["H0_m"] == pytest.approx(140) and "DEMO" in c["H0_origin"] and "DEMO" in c["Q_origin"]
    # static pressure at the low point: 140 - 102.9 = 37.1 m; 10 kN/m3 x 37.1 / 100 = 3.71 bar
    assert c["P_stat_max_bar"] == pytest.approx(3.71, rel=0.01)
    assert c["PN_ok"] == c["P_dyn_ok"] == c["surge_ok"] == OK
    assert c["T_closure_s"] == 0 and "DEMO" in c["summary"]
    study = json.loads(
        (res.files["results"].parent / c["folder"] / "results.json").read_text(encoding="utf-8")
    )["study"]
    assert c["P_min_m"] == study["water_hammer"][0]["P_min_m"]
    assert c["T_min_s"] == study["water_hammer"][0]["T_min_s"]


def test_failed_checks_are_results(data):
    c = _cells(data, "d_hill")  # climbs 45 m with a DEMO head of 30 m
    assert (c["state"], c["P_dyn_ok"], c["cavitation_ok"]) == (BCFG["states"]["done"], KO, KO)
    assert c["T_min_s"] == BCFG["no_closure_time"] and c["PN_ok"] == OK
    assert c["H0_required_m"] > c["H0_m"]
    by_key = {k["key"]: k for k in data["checks"]}
    assert by_key["P_air"]["failed"] == ["d_hill"] and by_key["P_air"]["n_profiles"] == 4
    assert by_key["other"]["n_profiles"] == 0  # every check of the engine has its own line


def test_equipment_without_reference(data):
    valley, hill = _cells(data, "a_valley"), _cells(data, "d_hill")
    # the low point (PK 300) is on the plan and proposed; no ventouse was read
    assert (valley["vidange_real"], valley["vidange_proposed"]) == (1, 1)
    assert (valley["vidange_recall"], valley["vidange_precision"]) == (1.0, 1.0)
    assert valley["vidange_extras"] == 0
    assert valley["ventouse_real"] == BCFG["none_read"]
    assert hill["ventouse_real"] == hill["vidange_real"] == NA  # no meta.json
    for c, kind in ((valley, "ventouse"), (hill, "ventouse"), (hill, "vidange")):
        assert {c[f"{kind}_{k}"] for k in ("recall", "precision", "extras")} == {NA}
        assert isinstance(c[f"{kind}_proposed"], int)


def test_import_status(data):
    got = {r["name"]: r["cells"]["import_status"] for r in data["rows"] if r["state"] == "done"}
    assert got == {"a_valley": "ok", "c_variant": "incomplet", "d_hill": NA, "e_route": "ok"}
    assert "1 planche lue sur 2" in _cells(data, "c_variant")["flags"]


# Likely duplicates ------------------------------------------------------------------------------


def test_common_intervals():
    a = [(30.0, 1.0, 2.0), (30.0, 2.0, 3.0), (20.0, 3.0, 5.0), (30.0, 5.0, 4.0)]
    assert batch.common(a, a[1:3], 2) == {1, 2}
    assert batch.common(a, [(9.0, 0.0, 1.0), *a[:2], (30.0, 3.0, 9.0), a[3]], 2) == {0, 1}
    assert batch.common(a, [(d, z2, z1) for d, z1, z2 in reversed(a)], 2) == {0, 1, 2, 3}
    assert batch.common(a, [a[0]], 2) == set()


def test_duplicates_and_totals(data):
    assert [(d["a"], d["b"], d["kind"], d["common_m"]) for d in data["duplicates"]] == [
        ("a_valley", "c_variant", "ground", 150),  # 5 intervals of 30 m
        ("a_valley", "e_route", "route", 0),  # plan P-1 = p 1, end N1 = n-1, two PDFs
    ]
    rows = {r["name"]: r for r in data["rows"]}
    assert [rows[n]["group"] for n in ("a_valley", "c_variant", "e_route", "d_hill")] == [
        "D1", "D1", "D1", None,
    ]  # fmt: skip
    assert "c_variant" in rows["a_valley"]["cells"]["duplicates"]
    # lengths 600 + 210 + 900 + 300; 150 m surveyed twice; longest of the group: 600
    assert data["totals"]["length_m"] == pytest.approx(2010)
    assert data["totals"]["length_unique_m"] == pytest.approx(2010 - 150)
    assert data["totals"]["length_group_m"] == pytest.approx(600 + 900)


# Workbook ---------------------------------------------------------------------------------------


def test_workbook(res, data):
    wb = openpyxl.load_workbook(res.files["workbook"])
    assert wb.sheetnames == ["Synthèse", "Vérifications", "Détail", "Doublons probables", "Légende"]
    for ws in wb:
        assert ws["A1"].value == CFG["notice"] == ws.oddHeader.center.text
    ws = wb["Synthèse"]
    heads = [c.value for c in ws[4]]
    assert heads == [c[1] for c in BCFG["columns"]]
    assert [ws.cell(i, 1).value for i in range(5, 12)] == [r["name"] for r in data["rows"]]
    for i, r in enumerate(data["rows"], start=5):
        for c, v in zip(ws[i], r["cells"].values(), strict=True):
            same = pytest.approx(v) if isinstance(v, int | float) else v or None
            assert c.value == same, c.coordinate
    j = [c[0] for c in BCFG["columns"]].index("length_unique_m") + 1
    letter = openpyxl.utils.get_column_letter(j)
    assert ws.cell(13, j).value == f"=SUM({letter}5:{letter}11)"
    legend = " ".join(str(v) for r in wb["Légende"].iter_rows(values_only=True) for v in r if v)
    for word in ("DEMO", "À confirmer", "H0 et Q", "Doublons probables", "NE PAS UTILISER"):
        assert word in legend
    assert {r["name"] for r in data["rows"] if r["errors"]} <= {
        r[0].value for r in wb["Détail"].iter_rows(min_row=5)
    }


# CLI --------------------------------------------------------------------------------------------


def test_cli_exit_codes(src, tmp_path, capsys):
    assert main(["reseau-batch", str(tmp_path / "absent")]) == 2
    (tmp_path / "empty").mkdir()
    assert main(["reseau-batch", str(tmp_path / "empty")]) == 2
    assert "Aucun profil CSV" in capsys.readouterr().err

    good = tmp_path / "good"  # its checks fail: a result, so exit code 0
    good.mkdir()
    (good / "d_hill.csv").write_bytes((src / "d_hill.csv").read_bytes())
    root = tmp_path / "out"
    assert main(["reseau-batch", str(good), "--out", str(root)]) == 0
    text = capsys.readouterr().out
    assert CFG["notice"] in text and "NON SATISFAITE(S)" in text and "Non vérifié sur 1" in text

    # workbook of the synthesis open in Excel: French message before any calculation
    book, results = (root / BCFG["files"][k] for k in ("workbook", "results"))
    before = results.stat().st_mtime_ns
    book.chmod(stat.S_IREAD)
    try:
        assert main(["reseau-batch", str(good), "--out", str(root)]) == 1
    finally:
        book.chmod(stat.S_IREAD | stat.S_IWRITE)
    got = capsys.readouterr()
    assert "reseau-synthese.xlsx est ouvert dans un autre programme" in got.err
    assert "calculé" not in got.out and results.stat().st_mtime_ns == before

    # file of one profile open: its row has the message, the other profile is calculated
    (good / "b_broken.csv").write_text(_csv(ROUTE), encoding="utf-8")
    note = root / "reseau-d-hill" / CFG["files"]["note"]
    note.chmod(stat.S_IREAD)
    try:
        assert main(["reseau-batch", str(good), "--out", str(root)]) == 1
    finally:
        note.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert "note_adduction.docx est ouvert" in capsys.readouterr().out
    states = {r["name"]: r["state"] for r in json.loads(results.read_text("utf-8"))["rows"]}
    assert states == {"b_broken": "done", "d_hill": "error"}


# Real data (private: skipped without the files) -------------------------------------------------


@pytest.mark.skipif(not REAL.is_dir(), reason="données privées absentes")
def test_real_duplicates():
    """The two PL-06 PDFs overlap; no other pair of drawings does."""
    rows, surveys = [], {}
    for path in batch.list_profiles(REAL):
        pts = batch.scenarios.load_profile(path).points
        rows.append(batch.BatchRow(
            name=path.stem, state="done", summary="", **batch._names(batch._safe_meta(path)),
            data=batch.BatchData.model_construct(length_m=pts[-1].pk_m - pts[0].pk_m),
        ))  # fmt: skip
        surveys[path.stem] = batch.intervals([(p.pk_m, p.tn_m) for p in pts])
    batch.mark_duplicates(rows, surveys, BCFG["duplicates"])
    pdfs = {r.name: r.source_pdf for r in rows}
    pairs = {frozenset((r.name, d.name)) for r in rows for d in r.duplicates}
    assert len(pairs) == 6
    for a, b in pairs:
        assert pdfs[a] != pdfs[b] and all(pdfs[n].startswith("PL-06") for n in (a, b))
