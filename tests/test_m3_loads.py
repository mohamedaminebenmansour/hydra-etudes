"""M3 loads — demo 100 m3 / 20 m, ag = 0.15 g, soil B (hand calculations, DEMO config).

Geometry (test_m2_geometry): D 6.00, Hw 3.55, Hp 3.85, e 0.20, shaft 3.60/3.10 x 20.95,
raft 7.20 x 0.80 at -2.00, z_floor 20.00, z_top 24.30.
"""

import copy
import math

import pytest

from hydra_etudes import m2_geometry as m2
from hydra_etudes import m3_loads as m3
from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

REL = 0.01



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def geo():
    return m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20))[0]


@pytest.fixture(scope="module")
def demo(geo):
    return m3.run(geo, ag_g=0.15, soil_class="B")


def test_takedown(demo):
    td = demo[0].takedown
    w = {r.name: r.weight_kn for r in td.rows}
    assert w["wall"] == pytest.approx(374.95, rel=REL)  # 25 * 14.998
    assert w["shaft"] == pytest.approx(1378.0, rel=REL)  # 25 * 55.12
    # waterproofing 0.2 * (pi*6*3.85 + pi*36/4) = 0.2 * 100.84 = 20.17
    assert w["waterproofing"] == pytest.approx(20.17, rel=REL)
    assert td.W_water_kn == pytest.approx(1003.7, rel=REL)  # 10 * 100.37
    # roof 128.29 + top ring 44.53 + wall 374.95 + bottom ring 100.53 + slab 176.71 + wp 20.17
    assert td.G_container_kn == pytest.approx(845.18, rel=REL)
    assert td.G_empty_kn == pytest.approx(3037.5, rel=REL)  # + shaft 1378.03 + raft 814.30
    assert td.G_full_kn == pytest.approx(4041.3, rel=REL)
    # zg_full = (3037.5*9.812 + 1003.7*21.775) / 4041.3 = 12.78
    assert td.zg_full_m == pytest.approx(12.78, rel=REL)
    # Q = 1.0*pi*3.2^2 + 1.5*pi*(4.0^2 - 3.2^2) = 32.17 + 27.14
    assert td.Q_live_kn == pytest.approx(59.31, rel=REL)
    assert {r.name: r.weight_t for r in td.rows}["water"] == pytest.approx(100.37, rel=REL)


def test_hoop_bands_both_conventions():
    b = m3.hoop_bands(10, 3.55, 3.0, 1.0, "bottom_edge")
    assert [x.T_kn_per_m for x in b.bands] == pytest.approx([106.5, 76.5, 46.5, 16.5])
    assert b.T_max_kn_per_m == pytest.approx(106.5)
    m = m3.hoop_bands(10, 3.55, 3.0, 1.0, "mid_band")
    # band 1 mid at 0.5 m: h = 3.05 -> 91.5 ; band 4 (3.00-3.55) mid 3.275 -> h 0.275 -> 8.25
    assert m.bands[0].T_kn_per_m == pytest.approx(91.5)
    assert m.bands[-1].T_kn_per_m == pytest.approx(8.25)
    with pytest.raises(ValueError):
        m3.hoop_bands(10, 3.55, 3.0, 1.0, "top")  # type: ignore[arg-type]


def test_hoop_ids_match_spec_00(demo):
    t = Trace()
    t.add(*demo[1])
    assert t.get("M3.HOOP.B1").substituted == "T = 10.0 × 3.55 × 3.00"


def test_wind(demo):
    w = demo[0].wind
    assert w.kH_top == pytest.approx(1.2544, rel=REL)  # 2.5*(24.3+18)/(24.3+60)
    assert w.delta == pytest.approx(0.8028, rel=REL)  # 0.82 - 0.43*0.04
    assert w.q10_extreme_kpa == pytest.approx(1.225, rel=REL)
    # analytic: int 2.5(z+18)/(z+60) * width dz = 106.9 m2 over the 4 width zones
    # V = 0.7 * (0.8028*0.6) * 106.9 = 36.0 kN
    assert w.V_kn == pytest.approx(36.0, rel=REL)
    assert w.V_extreme_kn == pytest.approx(1.75 * w.V_kn, rel=1e-9)
    # raft-underside moment = shaft-base moment + V * raft thickness (same loads, longer arm)
    assert w.M_raft_knm == pytest.approx(w.M_shaft_base_knm + w.V_kn * 0.8, rel=1e-6)


def test_wind_height_factor_refs():
    c = load_config("wind")
    assert m3.wind_height_factor(20, c) == pytest.approx(1.1875)  # ref_03
    assert 70 * m3.wind_height_factor(32.7, c) == pytest.approx(95.7, rel=0.005)  # ref_02


def test_periods(demo):
    p = demo[0].periods
    assert p.I_m4 == pytest.approx(3.711, rel=REL)  # pi/64*(3.6^4-3.1^4)
    assert p.K_kn_m == pytest.approx(38950, rel=REL)  # 3*32.164e6*3.711/20.95^3
    assert p.m_empty_t == pytest.approx(130.45, rel=REL)  # (845.18 + 1378.03/3)/10
    assert p.T_empty_s == pytest.approx(0.3636, rel=REL)
    assert p.m_full_t == pytest.approx(230.83, rel=REL)
    assert p.T_full_s == pytest.approx(0.4837, rel=REL)


def test_housner_ref_03():
    r = m3.housner_ratios(6.0, 3.55, 9.81, load_config("seismic"))
    assert r["mi_over_m"] == pytest.approx(0.6138, rel=0.005)
    assert r["mc_over_m"] == pytest.approx(0.3789, rel=0.005)
    assert r["hi_m"] == pytest.approx(1.331, rel=0.005)
    assert r["hc_m"] == pytest.approx(2.252, rel=0.005)
    assert r["Tc_s"] == pytest.approx(2.594, rel=0.005)


def test_housner_slender_tank():
    # H/D = 1.0 > 0.75: hi = H (0.5 - 0.09375 * D/H) = 4 * 0.40625 = 1.625
    r = m3.housner_ratios(4.0, 4.0, 9.81, load_config("seismic"))
    assert r["hi_m"] == pytest.approx(1.625, rel=REL)


def test_seismic(demo):
    s = demo[0].seismic
    assert s.ag_m_s2 == pytest.approx(1.4715, rel=REL)  # 0.15 * 9.81
    assert s.Ti_s == pytest.approx(0.4412, rel=REL)  # 2 pi sqrt((61.61+130.45)/38950)
    assert s.Sd_i_m_s2 == pytest.approx(2.943, rel=REL)  # plateau: 1.4715*1.2*2.5/1.5
    # convective Sd (spec): Tc = 2.594 > TD = 2, q_c = 1, eta(0.5 %) = 1.348
    # Sd = 1.4715*1.2*1.348*2.5*0.5*2.0/2.594^2 = 0.8847 (> 0.2 ag = 0.294)
    assert s.Sd_c_m_s2 == pytest.approx(0.8847, rel=REL)
    assert s.Vi_kn == pytest.approx(565.2, rel=REL)  # 192.06 * 2.943
    assert s.Vc_kn == pytest.approx(33.65, rel=REL)  # 38.03 * 0.8847
    assert s.V_kn == pytest.approx(math.hypot(565.2, 33.65), rel=REL)
    assert s.d_max_m == pytest.approx(0.2273, rel=REL)  # 0.84*3*0.8847/9.81
    assert s.d_i_m == pytest.approx(0.02177, rel=REL)  # 1.5*2.943*(0.4412/6.2832)^2
    assert s.d_c_m == pytest.approx(0.1508, rel=REL)  # 1.0*0.8847*(2.594/6.2832)^2
    assert s.M_raft_knm == pytest.approx(s.M_shaft_base_knm + s.V_kn * 0.8, rel=1e-6)


@pytest.mark.parametrize(
    "t, expected",
    [
        (0.0, 1.4715 * 1.2 * 2 / 3),  # T = 0: ag S 2/3
        (0.3, 2.943),  # plateau
        (1.0, 2.943 * 0.5 / 1.0),  # TC/T
        (3.0, max(2.943 * 0.5 * 2.0 / 9.0, 0.2 * 1.4715)),  # TC TD / T^2 (here 0.327)
        (10.0, 0.2 * 1.4715),  # lower bound beta ag
    ],
)
def test_design_spectrum(t, expected):
    soil = load_config("seismic")["soil"]["B"]
    assert m3.spectrum_design(t, 1.4715, soil, 1.5, load_config("seismic")) == pytest.approx(
        expected, rel=REL
    )


def test_no_seismic_when_ag_zero(geo):
    r, steps = m3.run(geo, ag_g=0.0)
    assert r.seismic is None
    t = Trace()
    t.add(*steps)
    assert "pas d'action sismique" in t.get("M3.SEIS.none").value
    assert {c.name for c in r.combinations} == {"ELU1", "ELU2", "ELS1", "ELS2"}
    assert len(r.combinations) == 8  # 4 combinations x EMPTY/FULL


def test_combinations(demo):
    rows = {(c.name, c.case): c for c in demo[0].combinations}
    assert len(rows) == 12
    # ELU1 EMPTY: 1.35 * (845.18 + 1378.03) + 1.5 * 59.31 = 3090.3
    assert rows["ELU1", "EMPTY"].N_shaft_base_kn == pytest.approx(3090.3, rel=REL)
    # FULL adds 1.35 * 1003.7 = 1355.0
    assert rows["ELU1", "FULL"].N_shaft_base_kn == pytest.approx(4445.3, rel=REL)
    assert rows["ELU1", "FULL"].N_raft_kn == pytest.approx(4445.3 + 1.35 * 814.3, rel=REL)
    w = demo[0].wind
    assert rows["ELU2", "FULL"].M_shaft_base_knm == pytest.approx(1.5 * w.M_shaft_base_knm)
    s = demo[0].seismic
    assert rows["ACC1", "FULL"].V_shaft_base_kn == pytest.approx(s.V_kn)
    assert rows["ACC1", "EMPTY"].V_shaft_base_kn == pytest.approx(s.V_empty_kn)
    # ACC2 = 0.8 G (no live load)
    assert rows["ACC2", "EMPTY"].N_shaft_base_kn == pytest.approx(0.8 * 2223.2, rel=REL)


def test_hydrodynamic_factor(geo):
    lcfg = copy.deepcopy(load_config("loads"))
    lcfg["hydrodynamic_factor"] = 0.2
    r, _ = m3.run(geo, cfgs={"loads": lcfg})
    assert r.takedown.W_water_kn == pytest.approx(1.2 * 1003.7, rel=REL)


def test_steps_and_runtime(demo):
    t = Trace()
    t.add(*demo[1])
    assert t.modules() == ["M3"]
    assert all(s.section.split(".")[0] in ("6", "7", "8") for s in t.steps)
    assert all(s.reference for s in t.steps)


def test_wind_moment_hand(demo):
    # analytic: int 2.5(z+18)/(z+60) (z + 1.2) width dz over the 4 width zones = 1678.3 m3
    # M_sb = 0.7 * 0.8028 * 0.6 * 1678.3 = 565.9 kNm (lever from the raft top, z = -1.2)
    assert demo[0].wind.M_shaft_base_knm == pytest.approx(565.9, rel=REL)
    # int 2.5(z+18)/(z+60) width dz = 69.13 + 4.02 + 30.02 + 3.72 = 106.89 m2
    # -> resultant at -1.2 + 1678.3 / 106.89 = 14.50 m above ground
    assert demo[0].wind.z_resultant_m == pytest.approx(14.50, rel=REL)


def test_seismic_empty_traced(demo):
    s = demo[0].seismic
    t = Trace()
    t.add(*demo[1])
    # T_empty = 2 pi sqrt(130.45 / 38950) = 0.3636 s -> plateau: Sd = 2.943
    assert t.get("M3.SEIS.Sd_empty").value == pytest.approx(2.943, rel=REL)
    assert s.V_empty_kn == pytest.approx(383.9, rel=REL)  # 130.45 * 2.943
    # zg_container = 18326 / 845.18 = 21.683 -> z_s = 1.683 ; L = 20 + 1.2 = 21.2
    # M = 383.9 * (21.2 + 1.683) = 8785 ; M_raft = 8785 + 383.9 * 0.8 = 9092
    assert s.M_shaft_base_empty_knm == pytest.approx(8785, rel=REL)
    assert t.get("M3.SEIS.M_raft_empty").value == pytest.approx(9092, rel=REL)
    assert s.M_raft_empty_knm == t.get("M3.SEIS.M_raft_empty").value


def test_convective_uses_design_spectrum(demo):
    t = Trace()
    t.add(*demo[1])
    assert "M3.SEIS.Se_c" not in t
    assert t.get("M3.SEIS.Vc").formula == "Vc = mc * Sd_c"
    assert t.get("M3.SEIS.d_max").formula == "d = k_s * R * Sd_c / g"
    assert t.get("M3.SEIS.eta_i").value == pytest.approx(1.0)  # sqrt(10/(5+5))
    assert t.get("M3.SEIS.eta_c").value == pytest.approx(1.348, rel=REL)  # sqrt(10/5.5)


def test_combination_rows_are_traced(demo):
    t = Trace()
    t.add(*demo[1])
    rows = demo[0].combinations
    for r in rows:
        pre = f"M3.COMB.{r.name}.{r.case}"
        assert t.get(f"{pre}.N_sb").value == r.N_shaft_base_kn
        assert t.get(f"{pre}.V_sb").value == r.V_shaft_base_kn
        assert t.get(f"{pre}.M_sb").value == r.M_shaft_base_knm
        assert t.get(f"{pre}.N_raft").value == r.N_raft_kn
        assert t.get(f"{pre}.V_raft").value == r.V_raft_kn
        assert t.get(f"{pre}.M_raft").value == r.M_raft_knm
    # ELU1 FULL: 1.35 * 2223.2 + 1.35 * 1003.7 + 1.5 * 59.31 (substituted, 3 s.f.)
    s = t.get("M3.COMB.ELU1.FULL.N_sb")
    assert s.value == pytest.approx(4445.3, rel=REL)
    assert s.substituted.startswith("N = 1.35 × 2220 + 1.35 × 1000 + 1.50 × 59.3")
    assert {r.case for r in rows} == {"EMPTY", "FULL"}


def test_takedown_totals_substituted(demo):
    t = Trace()
    t.add(*demo[1])
    g = t.get("M3.TD.G_empty")
    assert g.inputs and "W_wall" in g.inputs and "W_raft" in g.inputs
    assert "375" in g.substituted  # wall 374.95 kN
    assert g.value == pytest.approx(3037.5, rel=REL)
    zg = t.get("M3.TD.zg_empty")
    # zg_empty = (18326 + 1378.03 * 9.275 + 814.30 * (-1.6)) / 3037.5 = 9.812
    assert zg.value == pytest.approx(9.812, rel=REL)
    assert "z_shaft" in zg.inputs


def test_default_soil_class_from_config(geo):
    a, _ = m3.run(geo, ag_g=0.15)
    b, _ = m3.run(geo, ag_g=0.15, soil_class=load_config("seismic")["default_soil_class"])
    assert a.seismic.V_kn == b.seismic.V_kn
