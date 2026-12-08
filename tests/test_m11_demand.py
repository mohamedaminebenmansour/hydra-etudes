"""M11 project.yaml loader and demand (spec_M11 §1, §2.1): hand calculations, Chaâmba study, ref_07.

Hand values: synthetic project below; DEMO coefficients of config/etude_aep.yaml (livestock
5 L/head/d capped at 25 % of the domestic need, losses 15 %, Kj 1.25). Tolerance 1 % (CLAUDE.md).
"""

import copy
import csv

import pytest
import yaml

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import demand
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.m11_etude_aep.study_input import read_project
from hydra_etudes.trace import Trace

REL = 0.01
CFG = load_config("etude_aep")
CHAAMBA = ETUDE_ROOT / "chaamba"
PCT = [10, 10, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8]  # sum 100

SYNTH = {
    "project": {"name": "Synthèse", "horizon": {"start": 2020, "end": 2020}},
    "population": {"survey": "mars 2010", "total": 500, "agglomerated": 400, "dispersed": 100,
                   "per_group": {"A": 300, "B": 200}, "growth_rate": 0.02, "livestock_heads": 1000},
    "demand": {"dotation_grouped_l_d": {2020: 50}, "dotation_dispersed_l_d": 30,
               "monthly_distribution_pct": PCT},
    "pumping": {"design_q_l_s": 2.0, "design_q_m3_h": 7.2},
}  # fmt: skip


def _write(tmp_path, data):
    (tmp_path / "project.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), "utf-8")
    return tmp_path


@pytest.fixture
def synth(tmp_path):
    project, steps = read_project("synth", _write(tmp_path, SYNTH), CFG)
    return project, steps


def test_demand_year_by_hand(synth):
    """n = 10; (1.02)^10 = 1.21899; P_agg = 487.60, P_disp = 121.90;
    Q_dom = (487.60 × 50 + 121.90 × 30) / 1000 = 28.037 m3/d; livestock 1000 × 5 / 1000 = 5.0
    (< cap 0.25 × 28.037 = 7.009); Q_cons = 33.037; Q_moy = 33.037 × 1.15 = 37.993;
    Q_jmax = 1.25 × 37.993 = 47.491 m3/d = 0.5497 L/s; V_an = 365 × 37.993 = 13867;
    H_moy = 37.993 / (2 × 3.6) = 5.277 h; H_jmax = 47.491 / 7.2 = 6.596 h."""
    project, _ = synth
    y, steps = demand.demand_year(project, 2020, CFG)
    assert y.n_years == 10
    assert y.P_agg == pytest.approx(487.60, rel=REL)
    assert y.P_disp == pytest.approx(121.90, rel=REL)
    assert y.Q_dom_m3_d == pytest.approx(28.037, rel=REL)
    assert y.Q_liv_m3_d == pytest.approx(5.0, rel=REL)
    assert y.Q_moy_m3_d == pytest.approx(37.993, rel=REL)
    assert y.Q_jmax_m3_d == pytest.approx(47.491, rel=REL)
    assert y.Q_jmax_l_s == pytest.approx(0.5497, rel=REL)
    assert y.V_an_m3 == pytest.approx(13867, rel=REL)
    assert y.H_moy_h == pytest.approx(5.277, rel=REL)
    assert y.H_jmax_h == pytest.approx(6.596, rel=REL)
    assert y.implied_extra_m3_d is None  # no study value in the synthetic file
    assert all(s.id.startswith("M11.DEM.2020.") for s in steps)


def test_livestock_is_capped(tmp_path):
    """3000 heads × 5 L = 15 m3/d > cap 25 % × 28.037 = 7.009 m3/d -> 7.009."""
    data = copy.deepcopy(SYNTH)
    data["population"]["livestock_heads"] = 3000
    project, _ = read_project("synth", _write(tmp_path, data), CFG)
    y, steps = demand.demand_year(project, 2020, CFG)
    assert y.Q_liv_m3_d == pytest.approx(7.009, rel=REL)
    raw = next(s for s in steps if s.id == "M11.DEM.2020.Q_liv_brut")
    assert raw.value == pytest.approx(15.0, rel=REL)


def test_monthly_pumping_by_hand():
    """3650 m3/an, 10 % in January (31 d): 3650 × 0.10 / 31 = 11.774 m3/d, / (1 × 3.6) = 3.271 h;
    10 % in February (28 d): 13.036 m3/d, 3.621 h (the busiest month)."""
    months = CFG["demand"]["months"]
    pct = {m["code"]: p for m, p in zip(months, PCT, strict=True)}
    res, steps = demand.monthly_pumping(2020, 3650.0, pct, 1.0, months, "CALC", "test")
    jan, feb = res.months[0], res.months[1]
    assert jan.daily_m3 == pytest.approx(11.774, rel=REL)
    assert jan.pump_hours == pytest.approx(3.271, rel=REL)
    assert feb.days == 28 and feb.daily_m3 == pytest.approx(13.036, rel=REL)
    assert res.max_hours == pytest.approx(3.621, rel=REL)
    assert steps[0].id == "M11.DEM.MOIS.CALC.2020.Jan.Q"
    with pytest.raises(ValueError, match="mois absents"):
        demand.monthly_pumping(2020, 3650.0, {"Jan": 100}, 1.0, months, "CALC", "test")


def test_comparison_status():
    """tol 1 %, approx 5 % (etude_aep.demand.compare): 100.5 / 100 reproduit, 103 approché,
    80 non reproduit with the reason of the config."""
    status = {o: demand.compare_value("x", "x", 2020, o, 100.0, CFG)[0] for o in (100.5, 103, 80)}
    assert status[100.5].status == "reproduit"
    assert status[103].status == "approché"
    assert status[80].status == "non reproduit"
    assert status[80].diff_pct == pytest.approx(-20.0)
    assert CFG["demand"]["compare"]["reason_not_reproduced"] in status[80].note


def test_loader_detects_values_given_twice(tmp_path):
    """total 510 != 400 + 100 (2 %) and != sum of groups: two INCONSISTENT notes, nothing
    corrected."""
    data = copy.deepcopy(SYNTH)
    data["population"]["total"] = 510
    project, steps = read_project("synth", _write(tmp_path, data), CFG)
    assert project.population.total == 510
    keys = [n.key for n in project.notes]
    assert keys == ["population.total", "population.total"]
    assert all(n.status == "INCONSISTENT" and n.origin == "détectée" for n in project.notes)
    failed = {s.id for s in steps if s.check and not s.ok}
    assert failed == {"M11.PRJ.POP.total", "M11.PRJ.POP.groupes"}


def test_loader_refuses_an_out_of_date_config_note(tmp_path):
    cfg = copy.deepcopy(CFG)
    cfg["projects"]["synth"] = {"inconsistencies": [
        {"key": "pumping.design_q_l_s", "values": {"a": 2.0, "b": 3.0}, "used": 3.0, "why": "-",
         "source": "-"}]}  # fmt: skip
    with pytest.raises(ValueError, match="note à mettre à jour"):
        read_project("synth", _write(tmp_path, SYNTH), cfg)
    cfg["projects"]["synth"]["inconsistencies"][0]["used"] = 2.0
    project, _ = read_project("synth", tmp_path, cfg)
    assert project.notes[0].origin == "config" and project.notes[0].used == 2.0


def test_loader_errors_in_french(tmp_path):
    data = copy.deepcopy(SYNTH)
    del data["pumping"]
    with pytest.raises(ValueError, match="section 'pumping' absente"):
        read_project("synth", _write(tmp_path, data), CFG)
    data = copy.deepcopy(SYNTH)
    data["demand"]["monthly_distribution_pct"] = [50, 50]
    with pytest.raises(ValueError, match="12 valeurs"):
        read_project("synth", _write(tmp_path, data), CFG)


# --------------------------------------------------------------------------- #
# Chaâmba (public study, data/real/chaamba/)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def chaamba():
    return demand.run_demand("chaamba", CHAAMBA)


def test_chaamba_inconsistent_notes(chaamba):
    res, steps = chaamba
    notes = {n.key: n for n in res.notes}
    assert set(notes) == {
        "reservoir.volume_useful_m3", "rising_main.length_m", "rising_main.diameter",
        "distribution.total_length_m", "pumping.hours_per_day.2002", "distribution.pn_rule",
    }  # fmt: skip
    assert notes["reservoir.volume_useful_m3"].used == 20
    assert 2783 in notes["rising_main.length_m"].values.values()
    assert set(notes["distribution.total_length_m"].values.values()) == {8512.93, 8514, 8415}
    # 8.0 h printed, 27.7 / 3.6 = 7.69 h: kept as printed, flagged
    hours = notes["pumping.hours_per_day.2002"]
    assert hours.origin == "détectée" and hours.used == 8.0
    failed = [s.id for s in steps if s.check and not s.ok]
    assert failed == ["M11.PRJ.POMPE.heures.2002"]


def test_chaamba_demand_by_hand(chaamba):
    """Growth 0: 485 + 176 = 661 inhabitants in 2002 and 2017.
    Q_dom 2002 = (485 × 25 + 176 × 20) / 1000 = 15.645 m3/d;
    Q_dom 2017 = (485 × 36 + 3520) / 1000 = 20.98 m3/d.
    Study's mean day minus domestic: 27.7 - 15.645 = 12.055; 33.9 - 20.98 = 12.92 m3/d."""
    res, _ = chaamba
    y02, y17 = res.years[2002], res.years[2017]
    assert y02.P_total == pytest.approx(661) and y17.P_total == pytest.approx(661)
    assert y02.Q_dom_m3_d == pytest.approx(15.645, rel=REL)
    assert y17.Q_dom_m3_d == pytest.approx(20.98, rel=REL)
    assert y02.implied_extra_m3_d == pytest.approx(12.055, rel=REL)
    assert y17.implied_extra_m3_d == pytest.approx(12.92, rel=REL)


def test_chaamba_comparison_with_the_study(chaamba):
    """Kj: 34.6 / 27.7 = 1.249 vs 1.25 reproduit; hours 2017: 33.9 / 3.6 = 9.42 vs 9.4 reproduit,
    2002: 7.69 vs 8.0 approché; the needs themselves cannot be reproduced (no livestock dotation,
    no loss rate in the report): non reproduit, with the reason."""
    res, _ = chaamba
    c = {(x.key, x.year): x for x in res.comparisons}
    assert c["Kj", 2002].status == "reproduit" and c["Kj", 2017].status == "reproduit"
    assert c["H_moy_etude", 2017].status == "reproduit"
    assert c["H_moy_etude", 2002].status == "approché"
    assert c["H_moy_etude", 2002].diff_pct == pytest.approx(-3.82, abs=0.05)
    for key in ("Q_moy", "Q_jmax", "V_an"):
        assert c[key, 2002].status == "non reproduit", key
        assert "dotation du cheptel" in c[key, 2002].note


def test_chaamba_monthly_matches_monthly_csv(chaamba):
    """Monthly daily volume and pump hours from project.yaml (annual, %) = monthly.csv (1 %)."""
    res, _ = chaamba
    with open(CHAAMBA / "monthly.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 24
    study = {m.year: {r.code: r for r in m.months} for m in res.monthly if m.basis == "ETUDE"}
    for r in rows:
        ours = study[int(r["year"])][r["month"]]
        assert ours.pct == pytest.approx(float(r["pct_annual"]))
        assert ours.daily_m3 == pytest.approx(float(r["expected_daily_m3"]), rel=REL)
        assert ours.pump_hours == pytest.approx(float(r["expected_pump_hours"]), rel=REL)
    # by hand: 10106.9 × 0.06 / 31 = 19.56 m3/d, / 3.6 = 5.43 h; Feb 10106.9 × 0.07 / 28 = 25.27
    assert study[2002]["Jan"].daily_m3 == pytest.approx(19.56, rel=REL)
    assert study[2002]["Feb"].daily_m3 == pytest.approx(25.27, rel=REL)
    assert study[2017]["Jul"].pump_hours == pytest.approx(12.21, rel=REL)


def test_chaamba_steps_unique_and_traced(chaamba):
    _, steps = chaamba
    trace = Trace(steps=steps)  # raises on a duplicate id
    assert {s.id.split(".")[1] for s in trace.steps} == {"PRJ", "DEM"}
    assert all(s.module == "M11" and s.reference for s in trace.steps)


@pytest.mark.slow
def test_ref_07_monthly_pumping_green():
    report = validation.run()
    items = [i for i in report.items if i.block == "monthly_pumping"]
    assert len(items) == 48  # 2 years × 12 months × (daily, hours)
    assert all(i.result == validation.GREEN for i in items), validation.summary_text(report)


def test_unread_source_stays_grey(tmp_path):
    """A `source` entry whose data file is absent is kept as one grey item, never compared."""
    ref = {
        "id": "ref_x",
        "monthly_pumping": {
            "module": "m11_etude_aep.demand",
            "inputs": {"file": "data/absent/monthly.csv"},
            "expected": {"daily_m3": {"source": "monthly.csv expected_daily_m3", "tol": 0.01}},
        },
    }
    (tmp_path / "ref_x.yaml").write_text(yaml.safe_dump(ref), encoding="utf-8")
    report = validation.run(tmp_path)  # real adapter: not called
    (item,) = report.items
    assert item.key == "daily_m3" and item.result == validation.GREY
