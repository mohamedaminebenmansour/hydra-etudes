"""Default demo (config/ui_fr.yaml): `python -m hydra_etudes demo`, hand-checked results."""

import json
import math

import pytest

from hydra_etudes import __main__ as cli
from hydra_etudes import pipeline
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import check

REL = 0.01



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def demo_run(tmp_path_factory):
    """Run the CLI once; keep the StudyResult it produced."""
    root = tmp_path_factory.mktemp("demo")
    kept = []
    real = pipeline.run_study

    def spy(*args, **kw):
        kept.append(real(*args, **kw))
        return kept[-1]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pipeline, "run_study", spy)
        code = cli.main(["demo", "--out", str(root)])
    return code, kept[0], root


def test_demo_runs_and_all_checks_pass(demo_run):
    code, st, root = demo_run
    assert code == 0
    assert st.checks.total > 100 and st.checks.failed_ids == []
    assert st.results["LOOP"]["converged"]
    out = root / "demo-chateau-100-m3"
    assert (out / "note_de_calcul.docx").is_file()
    assert json.loads((out / "results.json").read_text(encoding="utf-8"))["checks"]["failed"] == 0


def test_demo_hydraulics_hand(demo_run):
    """Pn = 900 * 1.02^25 = 1476.5 -> 1477 ; Qmoy = 177.24 ; Qmax = 230.41 ;
    with 20 % losses 276.49 m3/day ; regulation 22.5 % -> 62.21 m3 ; + 30 = 92.21 m3 <= 100.
    C_fire = 120 + 30 * 3.55 / 100 = 121.065 m <= 123.55 m."""
    _, st, _ = demo_run
    r = st.results["M1"]
    assert r["Pn"] == 1477
    assert r["V_total_m3"] == pytest.approx(92.21, rel=REL)
    assert r["volume_ok"]
    assert r["levels"]["C_fire_m"] == pytest.approx(121.065, abs=0.01)


def test_demo_raft_hand(demo_run):
    """ACC2 FULL, ag 0.10 g: M = 13347.7 * 0.10 / 0.15 = 8898.5 kNm (Sd is linear in ag),
    N(Dr) = 2405.7 + 26.138 Dr^2 (test_design_loop). Partial uplift: e <= Dr/4, N/A' <= 200 kPa.
      Dr = 8.20: N = 4163.2, e = 2.137 > 2.050            -> fails
      Dr = 8.45: N = 4272.0, e = 2.083 <= 2.1125 ; R = 4.225, e/R = 0.4930
                 A' = 2 R^2 (acos 0.4930 - 0.4930 sqrt(1 - 0.4930^2)) = 22.36 m2
                 N/A' = 191.1 kPa <= 200                   -> OK
    """
    _, st, _ = demo_run
    m6 = st.results["M6"]
    assert m6["raft_d_m"] == pytest.approx(8.45)
    m = 13347.7 * 0.10 / 0.15

    def ecc(dr):
        return m / (2405.7 + 26.138 * dr**2)

    assert ecc(8.20) > 8.20 / 4 and ecc(8.45) <= 8.45 / 4
    k = ecc(8.45) / 4.225
    a_eff = 2 * 4.225**2 * (math.acos(k) - k * math.sqrt(1 - k**2))
    row = next(r for r in m6["rows"] if (r["combination"], r["case"]) == ("ACC2", "FULL"))
    assert a_eff == pytest.approx(22.36, rel=REL)
    assert row["e_m"] == pytest.approx(2.083, rel=REL)
    assert row["sigma_ref_kpa"] == pytest.approx(191.1, rel=REL)
    # no uplift in service: s_min >= 0 for every ELS and ELU row
    assert all(r["sigma_min_kpa"] >= 0 for r in m6["rows"] if r["type"] != "ACC")


def test_demo_prints_summary_and_failures(demo_run, monkeypatch, capsys, tmp_path):
    _, st, _ = demo_run
    bad = st.model_copy(deep=True)
    bad.trace.add(check("X.bad", "Forced failure", "a <= b", 2.0, 1.0, "m", "test"))
    seen = []
    for study in (st, bad):
        monkeypatch.setattr(pipeline, "run_study", lambda p, root, s=study: seen.append(p) or s)
        assert cli.main(["demo", "--out", str(tmp_path)]) == 0  # the study completed
    ok_txt, bad_txt = capsys.readouterr().out.split("PROTOTYPE - NOT FOR CONSTRUCTION")[1:]
    assert seen[0] == ProjectInput(**load_config("ui_fr")["demo_project"])
    assert f"Steps         : {len(st.trace.steps)}" in ok_txt
    assert f"{st.checks.total} (0 fail)" in ok_txt and "FAIL" not in ok_txt
    assert "8.45 m" in ok_txt and "Run time" in ok_txt
    assert str(tmp_path / "demo-chateau-100-m3") in ok_txt
    assert f"{st.checks.total + 1} (1 fail)" in bad_txt
    assert "FAIL X.bad: Forced failure" in bad_txt
