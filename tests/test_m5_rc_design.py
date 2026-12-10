"""M5 RC design — demo 100 m3 / 20 m, ag 0.15 g (hand calculations, DEMO config).

Materials: fc28 25, fe 400, ft28 2.1, fbu 14.17, fsu 347.8, sigma_s FTP 164.97,
FP 201.6 MPa; covers to bar axis: water 0.04, other 0.035 m.
"""

import copy
import math

import pytest

from hydra_etudes import m2_geometry as m2
from hydra_etudes import m3_loads as m3
from hydra_etudes import m4_structure as m4
from hydra_etudes import m5_rc_design as m5
from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

REL = 0.01



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def demo():
    g, _ = m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20))
    loads, _ = m3.run(g, ag_g=0.15, soil_class="B")
    st, _ = m4.analyze_support(g, loads, fe=False)
    res, steps = m5.run(g, loads, st)
    t = Trace()
    t.add(*steps)
    return res, t, g


def _el(res, name):
    return next(e for e in res.elements if e.element.startswith(name))


# --- pure helpers ----------------------------------------------------------------


def test_ring_tension_ref_02():
    # 0.423 MN / (400 / 1.15 MPa) = 12.16 cm2
    assert m5.ring_tension_steel(423, 400, 1.15) * 1e4 == pytest.approx(12.16, rel=REL)


def test_hoop_steel_ref_03():
    assert m5.hoop_steel(106.5, 164.97) * 1e4 == pytest.approx(6.456, rel=REL)


def test_circular_plate_ref_03():
    pc = load_config("rc_design")["plate"]
    m = m5.circular_plate_moments(40.0, 3.0, 0.0, pc)
    assert m["ss_center"] == pytest.approx(67.5)  # 3 * 40 * 9 / 16
    assert m["fixed_center"] == pytest.approx(22.5)  # 1 * 40 * 9 / 16
    assert m["fixed_edge"] == pytest.approx(-45.0)  # -40 * 9 / 8


def test_els_rect_hand():
    # M 50 kNm, As 10 cm2, b 1, d 0.30, n 15: y = 0.0810, I = 8.966e-4
    sbc, ss = m5.els_rect(50.0, 0.001, 1.0, 0.30, 15)
    assert sbc == pytest.approx(4520, rel=REL)
    assert ss == pytest.approx(183_160, rel=REL)


def test_choose_bars():
    rc = load_config("rc_design")
    # 10.5 cm2/m on 2 layers: HA8 would need 11/ml (s 9 cm < 10) -> HA10, 7/ml
    b = m5.choose_bars(10.5e-4, 2, rc)
    assert b.bar_mm == 10 and b.count == 7 and b.label.startswith("2 × 7 HA10/ml")
    assert b.As_prov_m2 * 1e4 == pytest.approx(11.0, rel=REL)
    # tiny area: minimum 5 bars/ml (s = 20 cm max)
    assert m5.choose_bars(0.5e-4, 1, rc).count == 5
    ring = m5.choose_ring_bars(10.5e-4, rc)
    assert ring.As_prov_m2 >= 10.5e-4 and ring.count <= 16


def test_wall_base_coefficient_interpolation():
    rc = load_config("rc_design")
    # x = 10.5: between 10 (0.0063) and 12 (0.0056)
    assert m5.wall_base_coefficient(10.5, rc) == pytest.approx(0.006125, rel=REL)


def test_annulus_limits_and_plastic_ring():
    sc = load_config("rc_design")["shaft_integration"]
    ann = m5._Annulus(1.8, 1.55, 0.035, sc)
    a_c = math.pi * (1.8**2 - 1.55**2)
    As, fbu, fsu, es = 0.01, 14_167.0, 347_826.0, 2e8
    n_t, _ = ann.forces(-1e5, As, fbu, fsu, es)  # NA far above: uniform tension (pivot A)
    n_c, _ = ann.forces(1e3, As, fbu, fsu, es)
    assert n_t[0] == pytest.approx(-As * fsu, rel=REL)  # pure tension: all steel yields
    assert n_c[0] == pytest.approx(fbu * a_c + As * fsu, rel=REL)  # pure compression
    # steel only, N = 0: plastic ring M = As fsu 2 r_mean / pi (pivot A keeps it a bit lower)
    m0 = ann.m_rd(0.0, As, 1e-6, fsu, es)
    # tension force inside the range (was out of range when only x > 0 was searched)
    assert ann.m_rd(-3200.0, As, fbu, fsu, es) > 0
    r_m = (1.8 - 0.035 + 1.55 + 0.035) / 2
    assert 0.90 < m0 / (As * fsu * 2 * r_m / math.pi) <= 1.0


# --- demo ------------------------------------------------------------------------


def test_wall_hoop_band_1(demo):
    res, t, _ = demo
    # As_ser = 106.5 / 164970 = 6.46 cm2 ; As_u = 1.35*106.5/347826 = 4.13 ; As_min = 0.2*2.1/400
    assert t.get("M5.WALL.B1.As_ser").value * 1e4 == pytest.approx(6.456, rel=REL)
    assert t.get("M5.WALL.B1.As_u").value * 1e4 == pytest.approx(4.134, rel=REL)
    assert t.get("M5.WALL.B1.As_min").value * 1e4 == pytest.approx(10.5, rel=REL)
    band = res.wall_bands[0]
    assert band["bars"].startswith("2 × 7 HA10/ml")
    # sigma_b = 106.5 / (0.20 + 15 * 11.0e-4) = 491.9 kPa <= 1.1 * 2.1 MPa
    assert band["sigma_b_kpa"] == pytest.approx(491.9, rel=REL)
    assert t.get("M5.WALL.B1.check_watertight").ok
    # explicit steps: As_req = max(...) = 10.5 ; 2 x 7 HA10 = 11.0 ; sigma_s = 106.5 / 11.0e-4
    assert t.get("M5.WALL.B1.As_req").value * 1e4 == pytest.approx(10.5, rel=REL)
    assert t.get("M5.WALL.B1.As_prov").value * 1e4 == pytest.approx(11.0, rel=REL)
    assert t.get("M5.WALL.B1.sigma_s").value == pytest.approx(96_860, rel=REL)
    assert t.get("M5.WALL.B1.check_sigma_s").ok and t.get("M5.WALL.B1.check_As").ok


def test_wall_base_bending(demo):
    _, t, _ = demo
    assert t.get("M5.WALL.base.h2de").value == pytest.approx(10.50, rel=REL)  # 3.55^2/(6*0.2)
    # M = 0.006124 * 10 * 3.55^3 = 2.740 ; Mu = 1.35 M = 3.699
    assert t.get("M5.WALL.base.Mser").value == pytest.approx(2.740, rel=REL)
    assert t.get("M5.WALL.base.Mu").value == pytest.approx(3.699, rel=REL)
    # base shear V0 = 19.50, Vu = 26.33 kN/m ; tau = 26.33 / 0.16 = 164.5 kPa
    assert t.get("M5.WALL.base.Vu").value == pytest.approx(26.33, rel=REL)
    assert t.get("M5.WALL.base.tau").value == pytest.approx(164.5, rel=REL)


def test_ring_plate_closed_forms():
    # support at the edge (b = a): Timoshenko simply supported, Mr(0) = 3 p a^2 / 16, Mr(a) = 0
    s = m5.ring_plate(40.0, 40.0, 10.0, 3.0, 3.0, 0.0)
    assert s.mr(0.0) == pytest.approx(67.5) and s.mr(3.0) == pytest.approx(0.0, abs=1e-9)
    # b -> a: the line load sits on the support, same moments
    assert m5.ring_plate(40.0, 40.0, 10.0, 3.0, 2.9999, 0.0).mr(0.0) == pytest.approx(67.5, rel=REL)
    # no load inside the ring: pure bending, Mr = Mt = const for r < b
    s = m5.ring_plate(0.0, 0.0, 10.0, 3.0, 1.5, 0.0)
    assert s.mr(0.0) == pytest.approx(s.mr(1.5)) == pytest.approx(s.mt(1.5))
    assert s.mr(3.0) == pytest.approx(0.0, abs=1e-9)  # free edge
    # ring reaction: total load / (2 pi b) = (40 pi 9 + 10 * 2 pi 3) / (2 pi 1.5) = 140 kN/m
    assert m5.ring_plate(40.0, 40.0, 10.0, 3.0, 1.5, 0.0).reaction() == pytest.approx(140.0)


def test_ring_plate_vs_finite_differences():
    # independent check: Ritz finite-difference energy solution, 4000 elements (scratch script)
    s = m5.ring_plate(56.36, 56.36, 49.15, 3.0, 1.675, 0.0)
    assert s.mr(0.0) == pytest.approx(-90.83, rel=REL)
    assert s.mr(1.675) == pytest.approx(-120.47, rel=REL)
    assert s.mt(1.675) == pytest.approx(-100.71, rel=REL)
    assert s.mt(3.0) == pytest.approx(-74.67, rel=REL)
    s = m5.ring_plate(41.75, 41.75, 36.2, 3.0, 1.675, 0.2)
    assert s.mr(1.675) == pytest.approx(-92.80, rel=REL)
    s = m5.ring_plate(100.0, 80.0, 0.0, 5.225, 1.675, 0.0)  # different load in / out
    assert s.mr(0.0) == pytest.approx(-449.27, rel=REL)
    assert s.mt(5.225) == pytest.approx(-216.21, rel=REL)


def test_bottom_slab_on_shaft(demo):
    _, t, _ = demo
    assert t.get("M5.SLAB.b").value == pytest.approx(1.675)  # (3.6 + 3.1) / 4
    assert t.get("M5.SLAB.p_ser").value == pytest.approx(41.75, rel=REL)  # 35.5 + 6.25
    assert t.get("M5.SLAB.p_u").value == pytest.approx(56.36, rel=REL)  # 1.35 * 41.75
    # edge: wall 374.95 + top ring 44.53 + bottom ring 100.53 + roof 128.30 = 648.3 kN
    assert t.get("M5.SLAB.G_edge").value == pytest.approx(648.3, rel=REL)
    assert t.get("M5.SLAB.Q_edge").value == pytest.approx(34.21, rel=REL)  # 1 * pi * 3.3^2
    assert t.get("M5.SLAB.q_ser").value == pytest.approx(36.21, rel=REL)  # 682.5 / (6 pi)
    assert t.get("M5.SLAB.q_u").value == pytest.approx(49.15, rel=REL)  # (875.2 + 51.3) / 18.85
    # elastic ring support (FD -120.47), inner panel SS 3*56.36*1.675^2/16, fixed /8
    assert t.get("M5.SLAB.Mrb_u").value == pytest.approx(-120.47, rel=REL)
    assert t.get("M5.SLAB.Mpos_u").value == pytest.approx(0.0, abs=0.01)  # all hogging
    assert t.get("M5.SLAB.Mss_u").value == pytest.approx(29.65, rel=REL)
    assert t.get("M5.SLAB.Mfix_u").value == pytest.approx(19.77, rel=REL)
    assert t.get("M5.SLAB.M_span_u").value == pytest.approx(29.65, rel=REL)  # envelope
    assert t.get("M5.SLAB.M_sup_u").value == pytest.approx(120.47, rel=REL)
    assert t.get("M5.SLAB.M_sup_ser").value == pytest.approx(92.80, rel=REL)
    # top face: mu = 120.43 / (0.21^2 * 14167) = 0.1928 ; alpha 0.2702 ; z 0.1873 ; As_u 18.49
    assert t.get("M5.SLAB.sup.mu").value == pytest.approx(0.1928, rel=REL)
    assert t.get("M5.SLAB.sup.As_u").value * 1e4 == pytest.approx(18.49, rel=REL)
    # shear outside the ring: (56.36 (9 - 2.806) / 2 + 49.15 * 3) / 1.675 = 192.3 kN/m
    assert t.get("M5.SLAB.V_u").value == pytest.approx(192.3, rel=REL)
    assert t.get("M5.SLAB.tau").value == pytest.approx(915.5, rel=REL)  # 192.3 / 0.21
    assert t.get("M5.SLAB.tau_lim").value == pytest.approx(1166.7, rel=REL)  # 0.07*25/1.5
    assert t.get("M5.SLAB.check_tau").ok


def test_roof_and_rings(demo):
    res, t, _ = demo
    # flat roof a = 3.1: pu = 1.35*3.75 + 1.5*1.0 = 6.5625 ; Mu = 3*6.5625*3.1^2/16 = 11.82
    assert t.get("M5.ROOF.Mu").value == pytest.approx(11.82, rel=REL)
    assert _el(res, "top ring beam").force == "Tu = 0.0 kN"  # flat roof: no thrust
    # top ring shear: Vu = 6.5625 * 3.1 / 2 = 10.17 kN/m ; tau = 10.17 / 0.26 = 39.1 kPa
    assert t.get("M5.RING.top.tau").value == pytest.approx(39.12, rel=REL)
    assert t.get("M5.RING.top.tau_lim").value == pytest.approx(2500.0)  # min(0.15*25/1.5, 4)
    # bottom ring: V0 = 0.15474 * 10 * 3.55^2 = 19.50 kN/m ; T = 19.50 * 3.0 = 58.50 kN
    assert t.get("M5.WALL.base.coefV").value == pytest.approx(0.15474, rel=REL)
    assert t.get("M5.RING.bottom.T").value == pytest.approx(58.50, rel=REL)
    assert t.get("M5.RING.bottom.Tu").value == pytest.approx(78.98, rel=REL)
    # bending from the slab on the shaft: Mu = |Mt(a)| * b = 74.67 * 0.4 = 29.87 kNm
    assert t.get("M5.RING.bottom.M_u").value == pytest.approx(29.87, rel=REL)
    # Au = (78.98 + 2 * 29.87 / 0.42) / 347826 = 6.36 cm2 ; As_min = 0.4*0.5*2.1/400 = 10.5
    assert t.get("M5.RING.bottom.Au").value * 1e4 == pytest.approx(6.36, rel=REL)
    assert t.get("M5.RING.bottom.As_req").value * 1e4 == pytest.approx(10.5, rel=REL)
    assert _el(res, "bottom ring beam").bars.label == "14 HA10"  # 11.0 cm2
    # sigma_s = (58.50 + 2 * 17.62 / 0.42) / 11.0e-4 = 129.5 MPa <= 165 MPa (FTP)
    assert t.get("M5.RING.bottom.sigma_s").value == pytest.approx(129_500, rel=REL)
    assert t.get("M5.RING.bottom.check_sigma_s").ok


def test_dome_roof():
    cfg = copy.deepcopy(load_config("geometry"))
    cfg["roof"]["type"] = "dome"
    g, _ = m2.run(m2.GeometryInput(V_m3=100), cfg=cfg)
    loads, _ = m3.run(g)
    st, _ = m4.analyze_support(g, loads, fe=False)
    res, steps = m5.run(g, loads, st)
    t = Trace()
    t.add(*steps)
    # R_d = 6.375, phi0 = asin(3/6.375) = 0.4900 rad ; p_ser = 2.5 + 1.0 = 3.5 kPa
    # Nphi = -3.5*6.375/(1+cos phi0) = -11.74 ; H = 11.74*cos phi0 = 10.36 kN/m ; T = 31.07 kN
    assert t.get("M5.ROOF.Nphi_ser").value == pytest.approx(-11.74, rel=REL)
    assert t.get("M5.ROOF.T_ring_ser").value == pytest.approx(31.07, rel=REL)
    assert _el(res, "roof dome").checks_ok


def test_shaft(demo):
    res, t, g = demo
    sh = _el(res, "shaft")
    assert t.get("M5.SHAFT.check_MRd").ok
    # governing: ACC2 FULL (same M as ACC1 FULL, lower N -> lower M_Rd), base section
    # N_Ed = 2581.6 kN, M_Ed = 12894.7 kNm; As is sized so that M_Rd = M_Ed
    step = t.get("M5.SHAFT.M_Rd")
    assert "ACC2 FULL" in step.title
    assert step.inputs["N_Ed"] == pytest.approx(2581.6, rel=REL)
    assert step.value == pytest.approx(12_894.7, rel=REL)
    # As_min = 0.25 % * pi (1.8^2 - 1.55^2) = 0.0025 * 2.631 = 65.8 cm2
    assert t.get("M5.SHAFT.As_min").value == pytest.approx(65.78e-4, rel=REL)
    # Hand As, thin ring rigid-plastic (ACC: fbu = 0.85*25/1.15 = 18.48 MPa, fsu = 400 MPa,
    # Ac = 2.631 m2, r = 1.675 m, concrete over 2a, all steel yielded):
    #   N = fbu Ac a/pi + As fsu (2a/pi - 1);  M = (fbu Ac r + 2 As fsu r) sin(a)/pi
    #   -> a = 24.06 deg, As_pl = 133.7 cm2.  Rigid-plastic over-estimates M_Rd (bars near
    #   the neutral axis are not yielded with strain compatibility), so As_pl is a lower
    #   bound: expect As_req in [As_pl, 1.06 As_pl] (engine 139.9 cm2, +4.7 %).
    as_req = t.get("M5.SHAFT.As_req").value
    assert 133.7e-4 <= as_req <= 1.06 * 133.7e-4
    # same plastic ring at As_req gives an upper bound of M_Rd:
    #   a from N: 18480*2.631 a/pi + 0.013995*400000 (2a/pi - 1) = 2581.6 -> a = 0.4296 rad
    #   M_pl = (18480*2.631*1.675 + 2*0.013995*400000*1.675) sin(a)/pi = 13 283 kNm
    assert step.value <= 13_283 * (1 + REL)
    # ELS: sigma = N/A + M/W (ELS2 FULL) = 3286.3/2.631 + 563.9/W
    w = math.pi * (1.8**4 - 1.55**4) / (4 * 1.8)
    assert t.get("M5.SHAFT.sigma_els").value == pytest.approx(3286.3 / 2.631 + 563.9 / w, rel=REL)
    # shear tau = 2 V / A (ACC1 FULL) = 2 * 566.2 / 2.631 = 430 kPa
    assert t.get("M5.SHAFT.tau").value == pytest.approx(430.4, rel=REL)
    assert sh.bars.As_prov_m2 >= sh.As_req_m2


def test_totals(demo):
    res, t, _ = demo
    assert res.all_ok
    # band 1: 11.0e-4 m2/m * 1.0 m * pi * 6.2 m * 7850 kg/m3 = 168.2 kg
    assert _el(res, "wall hoop band 1").steel_kg == pytest.approx(168.2, rel=REL)
    assert t.get("M5.STEEL.total").value == pytest.approx(res.steel_total_kg)
    assert len(t.get("M5.STEEL.total").inputs) == len(res.elements)
    assert t.modules() == ["M5"]
    assert all(s.section.startswith(("9.1", "9.2", "9.3", "9.4", "9.5.5")) for s in t.steps)


def test_every_element_names_its_steps(demo):
    """`step` = id prefix in the trace, `part` = M2 element; 7 HA25: 7 pi 2.5^2 / 4 = 34.36 cm2."""
    res, t = demo[:2]
    for e in res.elements:
        assert f"{e.step}.As_req" in t and f"{e.step}.As_min" in t, e.element
        if e.part != "shaft":  # the shaft step gives the total section, not one metre
            assert t.get(f"{e.step}.As_prov").value == pytest.approx(e.bars.As_prov_m2), e.element
    bars = next(e for e in res.elements if e.step == "M5.SLAB.sup").bars
    hand = bars.count * math.pi * (bars.bar_mm / 1000) ** 2 / 4
    assert t.get("M5.SLAB.sup.As_prov").value == pytest.approx(hand, rel=REL)
