"""M1 hydraulics — demo case P0 = 2500, 2 %/yr, 25 yr, 120 L/day (hand calculations).

Config DEMO values used: Kmax_j 1.3, Kmin_j 0.9, alpha 1.3, beta table (upper_row),
losses 20 %, fire 120 m3, pumping 24 h, class lt_10k, Hw 3.55 m, fonte pipes
V = 1.0 m/s, L = 25 m, eps = 0.1 mm, nu = 1.01e-6, drain 2 h.
"""

import copy
import math

import pytest

from hydra_etudes import m1_hydraulics as m1
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import Trace

REL = 0.01

DEMO = m1.HydraulicsInput(
    P0=2500,
    growth_rate=0.02,
    horizon_years=25,
    dotation_l_per_day=120,
    ground_level_tank_m=100.0,
    critical_ground_level_m=105.0,
    tank_volume_m3=100.0,
    tower_height_m=20.0,
    fire_reserve_m3=120,  # pinned: the hand values below use 120 m3
)


@pytest.fixture(scope="module")
def demo():
    return m1.run(DEMO)


def _trace(demo):
    t = Trace()
    t.add(*demo[1])  # also proves ids are unique
    return t


def test_needs(demo):
    r, _ = demo
    # Pn = 2500 * 1.02^25 = 4101.5 -> 4102
    assert r.Pn == 4102
    # year by year, for the chart: 2500 * 1.02^10 = 3047.5 (1.02^10 = 1.21899)
    assert len(r.population_by_year) == 26
    assert r.population_by_year[0] == 2500 and r.population_by_year[-1] == r.Pn
    assert r.population_by_year[10] == pytest.approx(3047.5, rel=REL)
    assert r.Qdom_m3_day == pytest.approx(492.24, rel=REL)  # 4102 * 120 / 1000
    assert r.extra_m3_day == 0.0
    assert r.Qmoy_j == pytest.approx(492.24, rel=REL)
    assert r.Qmax_j == pytest.approx(639.91, rel=REL)  # 1.3 * 492.24
    assert r.Qmin_j == pytest.approx(443.02, rel=REL)  # 0.9 * 492.24


def test_peak(demo):
    r, _ = demo
    assert r.beta == pytest.approx(1.4, rel=REL)  # 4102 -> row 6000
    assert r.Kmax_h_alpha_beta == pytest.approx(1.82, rel=REL)  # 1.3 * 1.4
    # Qmoy = 492.24 / 86.4 = 5.697 L/s ; Cp = 1.5 + 2.5 / sqrt(5.697) = 2.547
    assert r.Cp == pytest.approx(2.547, rel=REL)
    assert r.peak_method == "alpha_beta"
    assert r.Kmax_h == pytest.approx(1.82, rel=REL)
    assert r.Qp_m3_h == pytest.approx(48.53, rel=REL)  # 1.82 * 639.91 / 24
    assert r.Qp_l_s == pytest.approx(13.48, rel=REL)
    assert r.Qmax_j_total == pytest.approx(767.89, rel=REL)  # * 1.20
    assert r.Qp_total_m3_h == pytest.approx(58.23, rel=REL)


def test_hourly_balance(demo):
    r, _ = demo
    assert r.distribution_class == "lt_10k" and len(r.hourly_table) == 24
    assert r.hourly_table[0].supply_pct == pytest.approx(100 / 24)
    assert r.hourly_table[-1].cumulative_pct == pytest.approx(0.0, abs=1e-9)
    # cumulative max after hour 6: +16.0 % ; min after hour 21: -6.5 %
    assert r.dV_plus_pct == pytest.approx(16.0, rel=REL)
    assert r.dV_minus_pct == pytest.approx(6.5, rel=REL)
    assert r.V_reg_m3 == pytest.approx(172.78, rel=REL)  # 0.225 * 767.89
    assert r.V_total_m3 == pytest.approx(292.78, rel=REL)  # + 120
    assert r.V_simplified_m3 == pytest.approx(383.95, rel=REL)  # 0.5 * 767.89
    # given 100 m3 < 292.78 -> NOT OK, 192.78 m3 in another reservoir
    assert r.volume_ok is False
    assert r.V_other_reservoir_m3 == pytest.approx(192.78, rel=REL)


def test_hourly_balance_traced(demo):
    # supply 100/24 = 4.167 %/h ; R_00 = 4.167 - 1.0 = 3.167 ;
    # R_05 = 4 * 3.167 + 2.167 + 1.167 = 16.0 (max) ; R_20 = -6.5 (min) ; R_23 = 0
    t = _trace(demo)
    rs = [t.get(f"M1.CAP.R.{h:02d}") for h in range(24)]
    assert rs[0].value == pytest.approx(3.1667, rel=REL)
    assert rs[0].inputs == {"R_prev": 0.0, "S_h": pytest.approx(100 / 24), "C_h": 1.0}
    assert rs[5].value == pytest.approx(16.0, rel=REL)
    assert rs[20].value == pytest.approx(-6.5, rel=REL)
    assert rs[23].value == pytest.approx(0.0, abs=1e-9)
    for s, row in zip(rs, demo[0].hourly_table, strict=True):
        assert s.value == pytest.approx(row.cumulative_pct)
    dvp, dvm = t.get("M1.CAP.dV_plus"), t.get("M1.CAP.dV_minus")
    assert dvp.inputs == {"R_max": pytest.approx(16.0)} and "M1.CAP.R.05" in dvp.note
    assert dvm.inputs == {"R_min": pytest.approx(-6.5)} and "M1.CAP.R.20" in dvm.note
    assert dvp.substituted == "dV_plus = max(0, 16.0)"


def test_run_uses_passed_configs_without_io(monkeypatch):
    cfg = load_config("hydraulics")
    chk = copy.deepcopy(load_config("checks"))
    mat = copy.deepcopy(load_config("materials"))
    chk["hydraulics"]["min_service_pressure_kpa"] = 200.0
    mat["water"]["unit_weight_kn_m3"] = 9.81

    def _no_io(name):
        raise AssertionError(f"load_config({name!r}) called although config was passed")

    monkeypatch.setattr(m1, "load_config", _no_io)
    r, steps = m1.run(DEMO, cfg=cfg, checks=chk, materials=mat)
    # Pmin = 200 / 9.81 = 20.39 m ; Cr = 105 + 20.39 + 5 = 130.39 m
    assert r.levels.Pmin_m == pytest.approx(20.39, rel=REL)
    assert r.levels.Cr_m == pytest.approx(130.39, rel=REL)
    pmin = next(s for s in steps if s.id == "M1.LEV.Pmin")
    assert pmin.reference == "checks.yaml hydraulics.min_service_pressure_kpa"


def test_hourly_balance_pumping_hours():
    # 12 h pumping from 0 h, flat consumption 100/24: supply 8.333 %/h for 12 h,
    # cumulative rises to 12 * (8.333 - 4.167) = 50 %, then falls back to 0
    rows, plus, minus = m1.hourly_balance([100 / 24] * 24, 12, 0)
    assert plus == pytest.approx(50.0, rel=REL)
    assert minus == pytest.approx(0.0, abs=1e-9)
    assert sum(r.supply_pct for r in rows) == pytest.approx(100.0)


def test_levels(demo):
    lv = demo[0].levels
    assert lv.Pmin_m == pytest.approx(10.0, rel=REL)  # 100 kPa / 10 kN/m3
    assert lv.Cr_m == pytest.approx(120.0, rel=REL)  # 105 + 10 + 5
    assert lv.Hs_m == pytest.approx(20.0, rel=REL)  # 120 - 100
    assert lv.S_m2 == pytest.approx(28.17, rel=REL)  # 100 / 3.55
    assert lv.CTP_m == pytest.approx(123.55, rel=REL)
    assert lv.C_fire_m == pytest.approx(124.26, rel=REL)  # 120 + 120 / 28.17
    t = _trace(demo)
    assert t.get("M1.LEV.check_height").ok is True  # 20 >= 20
    assert t.get("M1.LEV.check_fire").ok is False  # 120 m3 fire reserve > 100 m3 tank


def test_pipes(demo):
    p = {row.role: row for row in demo[0].pipes}
    # inlet: Q = 767.89 / (24*3600) = 0.008888 m3/s ; D = sqrt(4Q/pi) = 0.1064 -> DN 125
    assert p["inlet"].Q_m3_s == pytest.approx(0.008888, rel=REL)
    assert p["inlet"].D_calc_m == pytest.approx(0.1064, rel=REL)
    assert p["inlet"].DN_mm == 125
    assert p["inlet"].V_m_s == pytest.approx(0.7242, rel=REL)
    # Re = 0.7242*0.125/1.01e-6 = 89 630 ; f (Swamee-Jain) = 0.02188 ;
    # dH = 0.02188 * 25/0.125 * 0.7242^2 / 19.62 = 0.1170 m
    assert p["inlet"].dH_m == pytest.approx(0.1170, rel=REL)
    assert p["inlet"].velocity_ok is True
    # outlet: Q = 58.23/3600 = 0.01618 ; D = 0.1435 -> DN 150 ; V = 0.9153
    assert p["outlet"].DN_mm == 150
    assert p["outlet"].V_m_s == pytest.approx(0.9153, rel=REL)
    assert p["overflow"].Q_m3_s == pytest.approx(p["inlet"].Q_m3_s)
    assert p["overflow"].velocity_ok is None  # gravity pipe: not checked
    # drain: Q = 100 / (2*3600) = 0.01389 ; D = 0.1330 -> DN 150 ; V = 0.786
    assert p["drain"].Q_m3_s == pytest.approx(0.01389, rel=REL)
    assert p["drain"].DN_mm == 150
    assert p["drain"].V_m_s == pytest.approx(0.786, rel=REL)
    assert _trace(demo).get("M1.PIPE.inlet.f").value == pytest.approx(0.02188, rel=REL)


def test_hazen_williams_option():
    cfg = copy.deepcopy(load_config("hydraulics"))
    cfg["head_loss_method"] = "hazen_williams"
    r, steps = m1.run(DEMO, cfg=cfg)
    # 10.67 * 25 * 0.008888^1.852 / (130^1.852 * 0.125^4.87) = 0.1285 m
    inlet = next(p for p in r.pipes if p.role == "inlet")
    assert inlet.method == "hazen_williams"
    assert inlet.dH_m == pytest.approx(0.1285, rel=REL)
    assert not any(s.id == "M1.PIPE.inlet.Re" for s in steps)


def test_peak_method_cp_and_beta_interpolate():
    cfg = copy.deepcopy(load_config("hydraulics"))
    cfg["beta_lookup"] = "interpolate"
    r, _ = m1.run(DEMO.model_copy(update={"peak_method": "cp"}), cfg=cfg)
    # beta = 1.5 + (4102-4000)/(6000-4000) * (1.4-1.5) = 1.4949
    assert r.beta == pytest.approx(1.4949, rel=REL)
    assert r.Kmax_h == pytest.approx(r.Cp)
    assert r.Kmax_h == pytest.approx(2.547, rel=REL)


def test_extra_needs_and_given_beta():
    extra = {"school": 10.0, "mosque": 5.0}
    r, steps = m1.run(DEMO.model_copy(update={"extra_needs_m3_day": extra, "beta": 1.2}))
    assert r.extra_m3_day == pytest.approx(15.0)
    assert r.Qmoy_j == pytest.approx(507.24, rel=REL)
    e = next(s for s in steps if s.id == "M1.NEED.extra")
    assert e.formula == "E = school + mosque"
    assert e.substituted == "E = 10.0 + 5.00"
    assert r.beta == 1.2


def test_cp_cap():
    # tiny village: 1.5 + 2.5/sqrt(Qmoy) > 3.0 -> capped at 3.0
    r, _ = m1.run(m1.HydraulicsInput(P0=50, horizon_years=0, dotation_l_per_day=50))
    assert r.Cp == pytest.approx(3.0)


def test_without_levels_or_given_volume():
    r, steps = m1.run(m1.HydraulicsInput(P0=2500))
    assert r.levels is None and r.volume_ok is None and r.V_given_m3 is None
    assert not any(s.id.startswith("M1.LEV.") for s in steps)
    # drain sized on V_total when no volume is given
    drain = next(p for p in r.pipes if p.role == "drain")
    assert drain.Q_m3_s == pytest.approx(r.V_total_m3 / 7200, rel=REL)


def test_select_dn_fallback_to_largest():
    dns = load_config("hydraulics")["materials"]["fonte"]["dn_list"]
    row, fits = m1.select_dn(5.0, dns)
    assert row["dn_mm"] == 1000 and fits is False
    row, fits = m1.select_dn(0.1, dns)
    assert row["dn_mm"] == 100 and fits is True


def test_config_tables_are_consistent():
    c = load_config("hydraulics")
    for name, table in c["hourly_distribution_pct"].items():
        assert len(table) == 24 and math.isclose(sum(table), 100.0), name
    for cl in c["distribution_classes"]:
        assert isinstance(cl["name"], str) and cl["name"] in c["hourly_distribution_pct"]


def test_all_steps_traced(demo):
    t = _trace(demo)
    assert t.modules() == ["M1"]
    for s in t.steps:
        assert s.section.startswith("3."), s.id
        assert s.reference and s.unit
    assert len(t.checks()) == 7  # volume, height, fire, inlet+outlet x (Vmin, Vmax)
    assert t.get("M1.POP.Pn").substituted == "Pn = 2500 × (1 + 0.0200)^25"


def test_from_project():
    p = ProjectInput(
        project_name="Demo",
        population=2500,
        dotation_l_per_day=120.0,
        tank_volume_m3=100.0,
        tower_height_m=20.0,
        ground_level_m=100.0,
        critical_user_level_m=105.0,
        support_type="shaft",
        soil_q_adm_kpa=100.0,
        wind_q_kpa=0.8,
        seismic_ag_g=0.1,
        soil_class="B",
    )
    inp = m1.HydraulicsInput.from_project(
        p, growth_rate=0.02, horizon_years=25, fire_reserve_m3=120
    )
    assert inp == DEMO
