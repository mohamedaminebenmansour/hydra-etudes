"""M11 reservoir behaviour (spec_M11 §2.2): hand calculations, Chaâmba study (annex 4), ref_07.

Hour h = [h, h+1); V(h) = min(V_u, max(0, V(h-1) + p(h) - c(h))), c = Q_j pct / 100, p = Q_p x 1 h.
Table from 6 h (config first_hour). Tolerance 1 % (CLAUDE.md), 0.01 m3 against the annex.
"""

import copy
import csv

import pytest
import yaml

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import reservoir_behaviour as rb
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.trace import Trace

REL = 0.01
CFG = load_config("etude_aep")
CHAAMBA = ETUDE_ROOT / "chaamba"
PCT = {6: 10, 7: 20, 8: 10, 9: 10, 16: 10, 17: 20, 18: 10, 19: 10}  # the study's distribution


def _vol(res):
    return {r.hour: r.volume_m3 for r in res.rows}


# --------------------------------------------------------------------------- #
# Hand calculations
# --------------------------------------------------------------------------- #


def test_helpers():
    assert rb.day_hours(CFG)[:3] == [6, 7, 8] and rb.day_hours(CFG)[-1] == 5
    assert rb.peak_hours(CFG) == {19, 20, 21, 22}
    order = rb.day_hours(CFG)
    assert rb.windows([23, 0, 1, 15], order) == ["15 h – 16 h", "23 h – 2 h"]
    assert rb.windows([5, 6, 7], order) == ["5 h – 8 h"]  # one window across the end of the table
    assert rb.windows([], order) == []


def test_given_schedule_overflow_and_deficit_by_hand():
    """Q_j 24 m3, 50 % at 6 h and 50 % at 18 h, Q_p 6 m3/h at 7 and 8 h, V_u = V_init = 10 m3.
    6 h: 10 - 12 = -2 -> V 0, déficit 2; 7 h: 6; 8 h: 6 + 6 = 12 -> V 10, excédent 2;
    18 h: 10 - 12 -> V 0, déficit 2. V_min 0: empty, not repeatable (V_fin 0 < 10)."""
    res, steps = rb.simulate("t", 24.0, {6: 50, 18: 50}, 6.0, 10.0, 10.0, CFG, [7, 8])
    v = _vol(res)
    assert v[6] == pytest.approx(0.0) and v[7] == pytest.approx(6.0)
    assert v[8] == pytest.approx(10.0) and v[18] == pytest.approx(0.0)
    assert res.deficit_m3 == pytest.approx(4.0, rel=REL)
    assert res.excess_m3 == pytest.approx(2.0, rel=REL)
    assert res.pumped_m3 == pytest.approx(12.0, rel=REL)
    assert res.effective_hours == pytest.approx((12 - 2) / 6, rel=REL)
    assert res.hours_on == 2 and res.windows == ["7 h – 9 h"]
    assert not res.never_empty and not res.min_volume_ok and not res.cycle_ok
    assert res.full_hours == pytest.approx(10.0)  # 8 h to 17 h
    assert res.first_full_hour == 8
    ids = {s.id for s in steps}
    assert {"M11.RES.t.06h.deficit", "M11.RES.t.08h.excedent", "M11.RES.t.18h.deficit"} <= ids
    failed = {s.id for s in steps if s.check and not s.ok}
    assert failed == {"M11.RES.t.jamais_vide", "M11.RES.t.volume_min", "M11.RES.t.cycle"}


def test_study_case_ete_2017_by_hand():
    """42.42 m3/d, pumping 8, 9, 15-19, 0-4 h at 3.6 m3/h, 20 m3 full at the start.
    6 h: 20 - 4.242 = 15.758; 7 h: - 8.484 = 7.274; 8 h: + 3.6 - 4.242 = 6.632; 9 h: 5.99;
    15 h: 9.59; 16 h: 8.948; 17 h: 4.064; 18 h: 3.422; 19 h: 2.78 (min); 0 h: 6.38;
    4 h: 17.18 + 3.6 = 20.78 -> 20, excédent 0.78. V_crit = 10 % x 20 = 2 m3 (DEMO)."""
    hours = [8, 9, 15, 16, 17, 18, 19, 0, 1, 2, 3, 4]
    res, steps = rb.simulate("e", 42.42, PCT, 3.6, 20.0, 20.0, CFG, hours)
    v = _vol(res)
    for h, exp in {6: 15.758, 7: 7.274, 8: 6.632, 9: 5.99, 15: 9.59, 16: 8.948, 17: 4.064,
                   18: 3.422, 19: 2.78, 0: 6.38, 4: 20.0}.items():  # fmt: skip
        assert v[h] == pytest.approx(exp, rel=REL), h
    assert res.v_min_m3 == pytest.approx(2.78, rel=REL) and res.hour_min == 19
    assert res.excess_m3 == pytest.approx(0.78, rel=REL)
    assert res.effective_hours == pytest.approx(42.42 / 3.6, rel=REL)  # day repeats
    assert res.v_crit_m3 == pytest.approx(2.0, rel=REL)
    assert res.never_empty and res.min_volume_ok and res.cycle_ok and res.full_ok
    assert res.full_hours == pytest.approx(2.0)  # 4 h and 5 h
    assert res.peak_hours_on == 1 and not res.peak_ok  # 19 h is in [19 h, 23 h)
    assert res.windows == ["8 h – 10 h", "15 h – 20 h", "0 h – 5 h"]


def test_auto_schedule_by_hand():
    """Mode AUTO, ete_2017 (42.42 m3/d, 3.6 m3/h, 20 m3): off-peak, stop when full, day top-up.
    6 h: 20 + 3.6 - 4.242 = 19.358; 7 h: 14.474; 8 h: 13.832; 9 h: 13.19; 10 h: 16.79;
    11 h: p = 20 - 16.79 = 3.21 -> 20; 16 h: 19.358; 17 h: 14.474; 18 h: 13.832;
    19 h (peak, no pump): 9.59 = min; 23 h: 13.19; 0 h: 16.79; 1 h: p 3.21 -> 20."""
    res, steps = rb.simulate("e", 42.42, PCT, 3.6, 20.0, 20.0, CFG)
    v = _vol(res)
    for h, exp in {6: 19.358, 7: 14.474, 10: 16.79, 11: 20.0, 18: 13.832, 19: 9.59,
                   22: 9.59, 23: 13.19, 0: 16.79, 1: 20.0}.items():  # fmt: skip
        assert v[h] == pytest.approx(exp, rel=REL), h
    assert res.mode == "AUTO"
    assert res.pump_hours == [6, 7, 8, 9, 10, 11, 16, 17, 18, 23, 0, 1]
    assert res.windows == ["6 h – 12 h", "16 h – 19 h", "23 h – 2 h"]
    assert res.v_min_m3 == pytest.approx(9.59, rel=REL)
    assert res.excess_m3 == pytest.approx(0.0, abs=1e-9)
    assert res.effective_hours == pytest.approx(42.42 / 3.6, rel=REL)
    assert res.peak_hours_on == 0 and res.never_empty and res.cycle_ok
    assert all(s.id.startswith("M11.RES.AUTO.e.") for s in steps)
    p19 = next(s for s in steps if s.id == "M11.RES.AUTO.e.19h.p")
    assert p19.value == 0.0 and "pointe STEG" in p19.note


def test_auto_night_window_only_by_hand():
    """day_top_up false: pumping from 23 h until full only. hiver_2002 (20.76 m3/d):
    no pumping in the day: 9 h 9.62, 16 h 7.544, 17 h 3.392, 18 h 1.316, 19 h: -0.76 -> 0
    (déficit 0.76); 23 h 3.6, 0 h 7.2 ... 3 h 18.0, 4 h: p = 2.0 -> 20, then stopped."""
    cfg = copy.deepcopy(CFG)
    cfg["reservoir_behaviour"]["auto_schedule"]["day_top_up"] = False
    res, _ = rb.simulate("h", 20.76, PCT, 3.6, 20.0, 20.0, cfg)
    v = _vol(res)
    assert v[18] == pytest.approx(1.316, rel=REL) and v[19] == 0.0
    assert res.deficit_m3 == pytest.approx(0.76, rel=REL)
    assert v[3] == pytest.approx(18.0, rel=REL) and v[4] == pytest.approx(20.0)
    assert res.pump_hours == [23, 0, 1, 2, 3, 4]
    assert res.pumped_m3 == pytest.approx(5 * 3.6 + 2.0, rel=REL)
    assert not res.never_empty


def test_distribution_sum_checked():
    steps = rb.check_distribution({6: 60, 18: 30}, CFG)
    assert steps[0].value == pytest.approx(90.0)
    assert steps[1].check is not None and not steps[1].ok


def test_read_cases_uses_input_columns_only(tmp_path):
    """No expected_v_m3 column: the cases are read all the same (the engine never reads it)."""
    f = tmp_path / "cases.csv"
    f.write_text(
        "case,cons_m3_day,pump_q_m3_h,v_init_m3,capacity_m3,pump_hours,hour\n"
        "a,10,2,5,8,23;0,6\na,10,2,5,8,23;0,7\n",
        encoding="utf-8",
    )
    (c,) = rb.read_cases(f)
    assert c.pump_hours == [23, 0] and c.hours == [6, 7] and c.capacity_m3 == 8.0
    f.write_text(
        "case,cons_m3_day,pump_q_m3_h,v_init_m3,capacity_m3,pump_hours,hour\n"
        "a,10,2,5,8,23,6\na,11,2,5,8,23,7\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cons_m3_day"):
        rb.read_cases(f)


# --------------------------------------------------------------------------- #
# Chaâmba (public study, data/real/chaamba/, annex 4)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def chaamba():
    return rb.run_reservoir("chaamba", CHAAMBA)


def _expected():
    with open(CHAAMBA / "reservoir_behaviour.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_chaamba_reproduces_the_four_cases(chaamba):
    """96 hourly volumes of annex 4 within 0.01 m3 (printed to 2-3 decimals)."""
    res, _ = chaamba
    rows = _expected()
    assert len(rows) == 96
    vol = {c.case: _vol(c) for c in res.cases}
    assert set(vol) == {"hiver_2002", "ete_2002", "hiver_2017", "ete_2017"}
    for r in rows:
        assert vol[r["case"]][int(r["hour"])] == pytest.approx(
            float(r["expected_v_m3"]), abs=0.01
        ), (r["case"], r["hour"])
    c = {x.case: x for x in res.cases}
    assert c["ete_2017"].v_min_m3 == pytest.approx(2.78, abs=0.01)
    assert c["hiver_2002"].v_min_m3 == pytest.approx(2.84, abs=0.01)
    assert all(x.never_empty and x.min_volume_ok and x.cycle_ok for x in res.cases)


def test_chaamba_peak_and_notes(chaamba):
    """The study pumps at 19 h in 3 cases (STEG peak [19, 23)): failed check, reproduced as is;
    the 20 m3 useful volume is the INCONSISTENT note of the loader."""
    res, steps = chaamba
    failed = sorted(s.id for s in steps if s.check and not s.ok)
    assert failed == [
        "M11.PRJ.POMPE.heures.2002", "M11.RES.ete_2002.pointe_STEG",
        "M11.RES.ete_2017.pointe_STEG", "M11.RES.hiver_2017.pointe_STEG",
    ]  # fmt: skip
    assert [n.key for n in res.notes] == ["reservoir.volume_useful_m3"]
    (remark,) = res.remarks
    assert "hiver_2002 (23 h)" in remark and "ete_2017 (19 h)" in remark
    k = {s.id: s.value for s in steps if s.id.endswith(".k_jour")}
    assert k["M11.RES.hiver_2002.k_jour"] == pytest.approx(0.75, rel=REL)
    assert k["M11.RES.ete_2017.k_jour"] == pytest.approx(1.25, rel=REL)


def test_chaamba_auto_vs_study(chaamba):
    """Proposed pumping: no peak hour, never empty, same stored volume (day repeats), higher
    minimum volume than the study's in every case."""
    res, _ = chaamba
    for k, a in zip(res.comparisons, res.auto, strict=True):
        assert a.peak_hours_on == 0 and a.never_empty and a.cycle_ok
        assert k.auto_effective_hours == pytest.approx(k.study_effective_hours, rel=REL)
        assert k.auto_v_min_m3 > k.study_v_min_m3
    ete = next(k for k in res.comparisons if k.case == "ete_2017")
    assert ete.auto_v_min_m3 == pytest.approx(9.59, rel=REL)
    assert ete.study_hours_on == 12 and ete.auto_hours_on == 12


def test_chaamba_steps_unique_and_traced(chaamba):
    _, steps = chaamba
    trace = Trace(steps=steps)
    assert {s.id.split(".")[1] for s in trace.steps} == {"PRJ", "RES"}
    assert all(s.module == "M11" and s.reference for s in trace.steps)


@pytest.mark.slow
def test_ref_07_reservoir_behaviour_green():
    report = validation.run()
    items = [i for i in report.items if i.block == "reservoir_behaviour"]
    assert len(items) == 96 + 2
    assert all(i.result == validation.GREEN for i in items), validation.summary_text(report)


# --------------------------------------------------------------------------- #
# Validator: absolute tolerance, unread source
# --------------------------------------------------------------------------- #


def test_validator_tol_abs():
    def item(expected, tol_abs):
        return validation.Item("r", "b", "m", "k", "exact", expected=expected, tol_abs=tol_abs)

    assert validation.compare(item(17.92, 0.01), 17.924).result == validation.GREEN
    assert validation.compare(item(17.92, 0.001), 17.924).result == validation.RED
    assert validation.compare(item(0.0, 0.01), 0.02).result == validation.RED


def test_reservoir_source_unread_stays_grey(tmp_path):
    ref = {
        "id": "ref_x",
        "reservoir_behaviour": {
            "module": "m11_etude_aep.reservoir_behaviour",
            "inputs": {"file": "data/absent/reservoir_behaviour.csv",
                       "hourly_distribution": "data/absent/h.csv"},
            "expected": {"hourly_volumes_m3": {"source": "reservoir_behaviour.csv expected_v_m3",
                                               "tol_abs": 0.01}},
        },
    }  # fmt: skip
    (tmp_path / "ref_x.yaml").write_text(yaml.safe_dump(ref), encoding="utf-8")
    report = validation.run(tmp_path)
    (it,) = report.items
    assert it.key == "hourly_volumes_m3" and it.result == validation.GREY
