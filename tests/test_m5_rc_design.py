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


def test_wall_base_bending(demo):
    _, t, _ = demo
    assert t.get("M5.WALL.base.h2de").value == pytest.approx(10.50, rel=REL)  # 3.55^2/(6*0.2)
    # M = 0.006124 * 10 * 3.55^3 = 2.740 ; Mu = 1.35 M = 3.699
    assert t.get("M5.WALL.base.Mser").value == pytest.approx(2.740, rel=REL)
    assert t.get("M5.WALL.base.Mu").value == pytest.approx(3.699, rel=REL)


def test_bottom_slab_envelope(demo):
    _, t, _ = demo
    assert t.get("M5.SLAB.p_ser").value == pytest.approx(41.75, rel=REL)  # 35.5 + 6.25
    assert t.get("M5.SLAB.p_u").value == pytest.approx(56.36, rel=REL)  # 1.35 * 41.75
    assert t.get("M5.SLAB.Mu_span").value == pytest.approx(95.11, rel=REL)  # 3*56.36*9/16
    assert t.get("M5.SLAB.Mu_edge").value == pytest.approx(63.41, rel=REL)  # 56.36*9/8
    # mu = 95.11 / (1 * 0.21^2 * 14167) = 0.152 ; alpha = 0.207 ; z = 0.1926 m
    assert t.get("M5.SLAB.span.mu").value == pytest.approx(0.1522, rel=REL)
    assert t.get("M5.SLAB.span.As_u").value * 1e4 == pytest.approx(14.20, rel=REL)


def test_roof_and_rings(demo):
    res, t, _ = demo
    # flat roof a = 3.1: pu = 1.35*3.75 + 1.5*1.0 = 6.5625 ; Mu = 3*6.5625*3.1^2/16 = 11.82
    assert t.get("M5.ROOF.Mu").value == pytest.approx(11.82, rel=REL)
    assert _el(res, "top ring beam").force == "Tu = 0.0 kN"  # flat roof: no thrust
    # bottom ring: T = 10 * 3.55 * 3.0 * 0.5 = 53.25 kN ; As_min = 0.4*0.5*2.1/400 = 10.5 cm2
    assert t.get("M5.RING.bottom.T").value == pytest.approx(53.25, rel=REL)
    assert _el(res, "bottom ring beam").As_req_m2 * 1e4 == pytest.approx(10.5, rel=REL)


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
    m_rd = t.get("M5.SHAFT.M_Rd").value
    assert 12_894.7 <= m_rd < 1.10 * 12_894.7  # governing ACC1 FULL, at most 10 % reserve
    assert t.get("M5.SHAFT.As_req").value >= t.get("M5.SHAFT.As_min").value
    # ELS: sigma = N/A + M/W (ELS2 FULL) = 3286.3/2.631 + 563.9/W
    w = math.pi * (1.8**4 - 1.55**4) / (4 * 1.8)
    assert t.get("M5.SHAFT.sigma_els").value == pytest.approx(3286.3 / 2.631 + 563.9 / w, rel=REL)
    # shear tau = 2 V / A (ACC1 FULL) = 2 * 566.2 / 2.631 = 430 kPa
    assert t.get("M5.SHAFT.tau").value == pytest.approx(430.4, rel=REL)
    assert sh.bars.As_prov_m2 >= sh.As_req_m2


def test_totals(demo):
    res, t, _ = demo
    assert res.all_ok
    assert res.steel_total_kg == pytest.approx(sum(e.steel_kg for e in res.elements))
    assert t.modules() == ["M5"]
    assert all(s.section.startswith(("9.1", "9.2", "9.3", "9.4", "9.5.5")) for s in t.steps)
