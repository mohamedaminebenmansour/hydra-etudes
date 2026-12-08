"""M11 comparison and outputs (spec_M11 §2.7, §3): compare.py, note APD, Excel annexes, EPANET
.inp, synoptic DXF, CLI `etude-aep`. Chaâmba (public study, data/real/chaamba/)."""

import shutil

import docx
import ezdxf
import openpyxl
import pytest
import wntr

from hydra_etudes.__main__ import main
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import compare as cmp
from hydra_etudes.m11_etude_aep.outputs import folder_name, run_outputs
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT

CHAAMBA = ETUDE_ROOT / "chaamba"
PROJECT = CHAAMBA / "project.yaml"
CFG = load_config("etude_aep")
OCFG = CFG["outputs"]
# ref_07 items waiting for the owner (docs/RUN_LOG.md E4-E6): the only rows allowed « À DÉCIDER »
PENDING = {"network_static.pn_choice", "quantities.by_DE_PN_m", "water_hammer.protection_effect"}

pytestmark = pytest.mark.skipif(not PROJECT.is_file(), reason="data/real/chaamba absent")


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    return run_outputs(PROJECT, tmp_path_factory.mktemp("out"), date="2026-12-06")


@pytest.fixture(scope="module")
def rows(out):
    return out.bundle.comparison.rows


# --------------------------------------------------------------------------- #
# compare.py
# --------------------------------------------------------------------------- #


def test_judge_by_hand():
    spec = {"tol_abs": 0.01}
    assert cmp.judge(1.005, 1.0, spec, 5.0) == cmp.OK
    assert cmp.judge(1.01, 1.0, spec, 5.0) == cmp.OK  # at the tolerance
    assert cmp.judge(1.04, 1.0, spec, 5.0) == cmp.APPROX  # 0.04 <= 5 x 0.01
    assert cmp.judge(1.06, 1.0, spec, 5.0) == cmp.NOT_REPRODUCED
    rel = {"tol_rel": 0.01, "approx_rel": 0.25}
    assert cmp.judge(116.96, 132.0, rel, 5.0) == cmp.APPROX  # -11.4 %
    assert cmp.judge(131.0, 132.0, rel, 5.0) == cmp.OK  # -0.76 %
    assert cmp.judge("PN16", "PN10", {}, 5.0) == cmp.NOT_REPRODUCED
    assert cmp.judge(True, True, {}, 5.0) == cmp.OK


def test_study_pn_from_the_table_of_lengths():
    de = {"1": 110, "2": 63, "3": 63, "4": 63}
    lengths = {"1": 100.0, "2": 1001.76, "3": 40.0, "4": 60.0}
    table = {"DE110_PN10": 100.0, "DE63_PN16": 1002.0, "DE63_PN10": 100.0}
    pn = cmp.study_pn(de, lengths, table, 0.5)
    assert pn == {"1": 10, "2": 16, "3": 10, "4": 10}


def test_every_exact_item_is_ok_except_the_owner_decisions(rows):
    exact = [r for r in rows if r.kind == "exact"]
    assert len(exact) > 200
    bad = [r for r in exact if r.status != cmp.OK and not (
        r.status == cmp.TO_DECIDE and r.key in PENDING)]  # fmt: skip
    assert not bad, bad
    assert {r.key for r in rows if r.status == cmp.TO_DECIDE} == PENDING
    approx = [r for r in rows if r.kind == "approx"]
    assert len(approx) == 2 and all(r.status in (cmp.OK, cmp.APPROX) for r in approx)


def test_to_decide_rows_and_info_figure(rows, out):
    pending = {r.item: r for r in rows if r.status == cmp.TO_DECIDE}
    assert pending["Conduite 9 (DE90) : PN"].ours == "PN16"
    assert pending["Conduite 9 (DE90) : PN"].study == "PN10"
    assert pending["Longueur DE90 PN10"].study == 920.0
    assert pending["Longueur DE90 PN10"].ours == pytest.approx(500.62, abs=0.01)
    text = out.bundle.comparison.to_decide["quantities.by_DE_PN_m"]
    assert "DE90_PN10 919.64 m" in text and "égales au tableau de l'étude" in text
    # every other pipe has the PN of the study
    pn = [r for r in rows if r.key == "network_static.pn_choice"]
    assert len(pn) == 12 and sum(r.status == cmp.OK for r in pn) == 11


def test_comparison_values_by_hand(rows):
    by = {(r.key, r.item): r for r in rows}
    q1 = by[("network_dynamic.flows_l_s", "Conduite 1 : débit")]
    assert (q1.ours, q1.study) == (pytest.approx(5.5, abs=0.01), 5.5)
    lift = by[("pumping_hmt.static_lift_surface_pump_m",
               "Hauteur géométrique de la pompe de surface")]  # fmt: skip
    assert lift.study == pytest.approx(776.54 - 676.4) and lift.status == cmp.OK
    v = by[("reservoir_behaviour.min_volume_m3", "ete_2017 : volume minimal")]
    assert v.study == pytest.approx(2.78) and v.status == cmp.OK
    assert by[("quantities.total_length_m", "Longueur totale du réseau")].status == cmp.OK
    inc = [r for r in rows if r.status == cmp.INCONSISTENT]
    assert {"distribution.pn_rule", "rising_main.diameter"} <= {r.item for r in inc}


def test_counts_and_tables(out, rows):
    c = out.bundle.comparison
    assert sum(c.counts.values()) == len(rows)
    assert list(c.counts) == CFG["compare"]["statuses"]
    for t in ("Besoins", "Consommation mensuelle", "Comportement du réservoir", "Pompage",
              "Coup de bélier", "Réseau : cas dynamique", "Réseau : cas statique",
              "Réseau : PN des conduites", "Quantités", "Incohérences de l'étude"):  # fmt: skip
        assert t in c.tables and any(r.table == t for r in rows)


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #


def test_files_written(out):
    assert out.folder.name == folder_name("chaamba") == "etude-chaamba"
    assert set(out.files) == {*OCFG["files"], "inp_dynamic", "inp_static"}
    assert all(p.is_file() and p.stat().st_size > 0 for p in out.files.values())


def _values(ws):
    return [c for row in ws.iter_rows(values_only=True) for c in row if c is not None]


def test_excel_annexes_in_the_study_layout(out):
    wb = openpyxl.load_workbook(out.files["workbook"])
    sh = OCFG["workbook"]["sheets"]
    names = [sh["summary"], sh["hydraulic"].format(case="dynamique"),
             sh["hydraulic"].format(case="statique"), sh["reservoir"], sh["monthly"],
             sh["compare"], sh["checks"]]  # fmt: skip
    assert wb.sheetnames == names
    for case in ("dynamique", "statique"):
        ws = wb[sh["hydraulic"].format(case=case)]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        heads = [r for r in rows if r[0] in ("COND", "NOEUD")]
        assert heads[0][:9] == OCFG["workbook"]["pipe_headers"]
        assert heads[1][:5] == OCFG["workbook"]["node_headers"]
        assert ws["A1"].value == OCFG["notice"]
    ws = wb[sh["hydraulic"].format(case="dynamique")]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    p1 = next(r for r in rows if r[0] == "1" and r[1] == "11")
    assert p1[3] == pytest.approx(35.09) and p1[6] == pytest.approx(5.5, abs=0.01)
    assert str(p1[9]).startswith("=I")  # loss of the pipe as a formula
    texts = _values(wb[sh["reservoir"]])
    for case in ("hiver_2002", "ete_2002", "hiver_2017", "ete_2017"):
        head = f"COMPORTEMENT DU RÉSERVOIR – {case} (horaires"
        assert any(isinstance(t, str) and t.startswith(head) for t in texts)
    texts = _values(wb[sh["monthly"]])
    assert any(isinstance(t, str) and t.startswith("CONSOMMATION MENSUELLE 2017") for t in texts)
    assert any(isinstance(t, str) and t.startswith("=$B$") for t in texts)
    ws = wb[sh["compare"]]
    statuses = [r[8] for r in ws.iter_rows(min_row=5, values_only=True)]
    assert len(statuses) == len(out.bundle.comparison.rows)
    assert statuses.count("À DÉCIDER") == out.bundle.comparison.counts["À DÉCIDER"]


def test_note_apd_chapters_and_comparison(out):
    d = docx.Document(out.files["note"])
    heads = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    ncfg = OCFG["note"]
    for n, ch in enumerate(ncfg["chapters"], 1):
        assert f"{n} {ch['title']}" in heads
    k = len(ncfg["chapters"])
    assert f"{k + 1} {ncfg['checks_title']}" in heads
    assert f"{k + 2} {ncfg['compare_title']}" in heads
    for t in out.bundle.comparison.tables:
        assert t in heads
    text = "\n".join(p.text for p in d.paragraphs)
    cells = "\n".join(c.text for t in d.tables for row in t.rows for c in row.cells)
    assert OCFG["notice"] in text and "openjicareport.jica.go.jp" in text + cells
    assert "À DÉCIDER" in cells and "INCONSISTENT" in text
    assert "distribution.pn_rule" in cells and "rising_main.diameter" in cells
    # every step id is printed (paragraph or annex row)
    ids = {s.id for s in out.bundle.trace.steps}
    printed = {i for i in ids if i in text or i in cells}
    assert printed == ids


def test_inp_files_load_and_run_in_wntr(out, tmp_path):
    nodes = {r["node"]: r for r in cmp._csv(CHAAMBA / "nodes.csv")}
    for case, col in (("dynamic", "hgl_dyn_m"), ("static", "hgl_stat_m")):
        wn = wntr.network.WaterNetworkModel(str(out.files[f"inp_{case}"]))
        assert wn.num_junctions == 12 and wn.num_pipes == 12 and wn.num_reservoirs == 1
        sim = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=str(tmp_path / case))
        heads = sim.node["head"].iloc[0]
        for nid, r in nodes.items():  # exponent 1.852: within 1.0 m of the study (ref_07)
            assert heads[nid] == pytest.approx(float(r[col]), abs=1.0)


def test_dxf_opens_without_audit_error(out):
    doc = ezdxf.readfile(out.files["drawing"])
    assert not doc.audit().errors
    msp = doc.modelspace()
    assert {e.dxf.layer for e in msp} <= set(OCFG["drawing"]["layers"])
    texts = [t.dxf.text for t in msp.query("TEXT")]
    assert "C10 DE63 PN16" in texts and "C9 DE90 PN16" in texts
    assert any(t.startswith("RÉSERVOIR") for t in texts)
    assert any(t.startswith("FORAGE") for t in texts)
    served = [r for r in cmp._csv(CHAAMBA / "nodes.csv") if float(r["demand_dyn_l_s"] or 0) > 0]
    assert len(served) == 8 and sum(t.startswith("BF ") for t in texts) == len(served)
    assert OCFG["notice"] in texts
    assert len(msp.query("CIRCLE")) == 13  # 12 junctions + the borehole


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def test_cli_real_data(tmp_path, capsys):
    assert main(["etude-aep", str(PROJECT), "--out", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "À DÉCIDER : network_static.pn_choice" in printed
    folder = tmp_path / "etude-chaamba"
    assert (folder / OCFG["files"]["note"]).is_file()
    assert (folder / "reseau_dynamique.inp").is_file()


def test_cli_errors(tmp_path):
    assert main(["etude-aep", str(tmp_path / "absent" / "project.yaml")]) == 2
    other = tmp_path / "inconnu"
    other.mkdir()
    shutil.copy(PROJECT, other / "project.yaml")
    assert main(["etude-aep", str(other / "project.yaml"), "--out", str(tmp_path)]) == 1


@pytest.mark.slow
def test_cli_cp1252_output_does_not_crash(tmp_path):
    """A cp1252 console or redirected output (Windows) must not stop the run on « ≤ »."""
    import os
    import subprocess
    import sys

    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    run = subprocess.run(
        [sys.executable, "-m", "hydra_etudes", "etude-aep", str(PROJECT), "--out", str(tmp_path)],
        capture_output=True, env=env, timeout=300,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr.decode("cp1252", "replace")
    assert b"Traceback" not in run.stderr
