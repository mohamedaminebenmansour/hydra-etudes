"""Review C6-C10 (2026-12-10): new defaults of the tank engine, hand-checked.

- C8 importance factor 1.2 (EN 1998-4 2.1.4, class III): ag = 1.2 * 0.10 * 9.81 = 1.1772 m/s2.
- C6 hydrodynamic hoop tension: wall force P at height h spread linearly over H (ACI 350.3-06
  5.3.3), w(y) = P / H^2 (4H - 6h - (6H - 12h) y / H); P = 100 kN, H = 4 m, h = 1.5 m:
  w(0) = 100 / 16 * 7 = 43.75, w(4) = 100 / 16 * 1 = 6.25 kN/m; integral 100 kN, moment 150 kNm.
  Hoop N = w / pi; N_E = sqrt(N_i^2 + N_c^2); seismic hoop steel As_E = (T + N_E) / fsu_acc.
- C7 raft: Mu = max(Mu_ELU, Mu_ACC * fsu / fsu_acc).
- C9 crack width: the hoop steel is raised until wk <= wk_lim, so the durability check passes.
- C10 temperature: Evj = 3700 * 25^(1/3) = 10819 MPa; wall e = 0.20 m, dT = 10 K, k = 0.5:
  M_T = 0.5 * 10.819e6 * 1e-5 * 10 * 0.04 / (12 * 0.8) = 2.254 kNm/m added to the ELS moment.
"""

from __future__ import annotations

import math

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m1_hydraulics as m1
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config
from hydra_etudes.m3_loads import wall_force_density
from hydra_etudes.m12_reservoir import durability
from hydra_etudes.models import ProjectInput

REL = 0.01


def _v(steps, sid):
    return next(s for s in steps if s.id == sid).value


@pytest.fixture(scope="module")
def shaft():
    return dl.design_structure(m2.GeometryInput(V_m3=100, tower_height_m=20), ag_g=0.10,
                               soil_class="B", q10_kpa=0.7, q_adm_kpa=200.0)  # fmt: skip


@pytest.fixture(scope="module")
def ground():
    return dl.design_structure(m2.GeometryInput(V_m3=100, support_type="ground"), ag_g=0.10,
                               soil_class="B", q10_kpa=0.7, q_adm_kpa=200.0)  # fmt: skip


def test_defaults_changed():
    assert load_config("seismic")["importance_factor"] == pytest.approx(1.2)
    assert load_config("durability")["crack_control"]["enabled"] is True
    assert load_config("rc_design")["thermal"]["enabled"] is True


def test_force_density_hand():
    assert wall_force_density(100, 1.5, 4, 0) == pytest.approx(43.75)
    assert wall_force_density(100, 1.5, 4, 4) == pytest.approx(6.25)
    n = 400
    ys = [(i + 0.5) * 4 / n for i in range(n)]
    total = sum(wall_force_density(100, 1.5, 4, y) for y in ys) * 4 / n
    moment = sum(wall_force_density(100, 1.5, 4, y) * y for y in ys) * 4 / n
    assert total == pytest.approx(100, rel=1e-3) and moment == pytest.approx(150, rel=1e-3)
    assert wall_force_density(100, 3.5, 4, 0) == 0.0  # h > 2H/3: clipped at 0, never negative


def test_c8_c6_hoop(shaft):
    st = shaft.steps
    assert _v(st, "M3.SEIS.ag") == pytest.approx(1.2 * 0.10 * 9.81, rel=REL)
    s = shaft.loads.seismic
    hw = shaft.geometry.Hw_m
    b1 = shaft.loads.hoop.bands[0]
    y = (
        b1.z_bottom_m
        if shaft.loads.hoop.convention == "bottom_edge"
        else ((b1.z_bottom_m + b1.z_top_m) / 2)
    )
    n_i = wall_force_density(s.mi_t * s.Sd_i_m_s2, s.hi_m, hw, y) / math.pi
    n_c = wall_force_density(s.mc_t * s.Sd_c_m_s2, s.hc_m, hw, y) / math.pi
    assert _v(st, "M3.HOOP.B1.N_i") == pytest.approx(n_i, rel=REL)
    assert b1.T_E_kn_per_m == pytest.approx(math.hypot(n_i, n_c), rel=REL)
    fsu_acc = 400_000.0  # fe / 1.0, kPa
    assert _v(st, "M5.WALL.B1.As_E") == pytest.approx((b1.T_kn_per_m + b1.T_E_kn_per_m) / fsu_acc,
                                                       rel=REL)  # fmt: skip


def test_c7_raft(shaft):
    st = shaft.steps
    ratio = (400 / 1.15) / 400
    exp = max(_v(st, "M6.RAFT.M_sup_u"), _v(st, "M6.RAFT.ACC.M_sup_u") * ratio)
    assert _v(st, "M6.RAFT.Mu_sup") == pytest.approx(exp, rel=REL)


def test_c10_thermal(shaft):
    st = shaft.steps
    assert shaft.geometry.e_wall_m == pytest.approx(0.20)
    assert _v(st, "M5.WALL.base.M_T") == pytest.approx(2.254, rel=REL)
    assert _v(st, "M5.WALL.base.Mser_T") == pytest.approx(
        _v(st, "M5.WALL.base.Mser") + 2.254, rel=REL
    )


def test_c9_crack_width_now_passes(ground):
    demo = load_config("ui_fr")["demo_project"]
    hyd = m1.run(m1.HydraulicsInput.from_project(ProjectInput(**demo)))[0]
    res, steps = durability.run(ground, hyd)
    cracks = [s for s in steps if s.id.startswith("M12.DUR.CRACK.") and s.id.endswith(".check")]
    assert cracks and all(s.check.ok for s in cracks)
    assert any(s.id == "M5.WALL.B1.As_crack" for s in ground.steps)


def test_demo_tank_all_checks_pass(shaft):
    checks = [s for s in shaft.steps if s.check is not None]
    assert checks and all(s.check.ok for s in checks)
    assert shaft.foundation.raft_d_m == pytest.approx(9.45, rel=REL)  # 8.45 before the review
