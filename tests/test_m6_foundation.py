"""M6 foundation — demo 100 m3 / 20 m, ag 0.15 g, q_adm = 200 kPa (hand calculations)."""

import copy
import math

import pytest

from hydra_etudes import m2_geometry as m2
from hydra_etudes import m3_loads as m3
from hydra_etudes import m6_foundation as m6
from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

REL = 0.01



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def geo_loads():
    g, _ = m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20))
    loads, _ = m3.run(g, ag_g=0.15, soil_class="B")
    return g, loads


@pytest.fixture(scope="module")
def demo(geo_loads, no_uplift_foundation):
    g, loads = geo_loads
    res, steps = m6.run(g, loads, 200.0, cfgs={"foundation": no_uplift_foundation})
    t = Trace()
    t.add(*steps)
    return res, t


def _row(res, name, case):
    return next(r for r in res.rows if r.combination == name and r.case == case)


def test_effective_area_circle():
    assert m6.effective_area_circle(1.0, 0.0) == pytest.approx(math.pi)
    # 2 (acos 0.5 - 0.5 sqrt(0.75)) = 1.2284
    assert m6.effective_area_circle(1.0, 0.5) == pytest.approx(1.2284, rel=REL)
    assert m6.effective_area_circle(1.0, 1.0) == 0.0


def _comb(loads, name, case):
    return next(c for c in loads.combinations if c.name == name and c.case == case)


def test_iterations_recorded(demo):
    res, t = demo
    # spec v1: no uplift and e <= Dr/8 for every combination -> ACC2 FULL governs
    assert res.converged and res.raft_d_m == pytest.approx(14.20)
    assert res.iterations[0]["Dr_m"] == pytest.approx(7.20)
    assert len(res.iterations) == 29  # 7.20 -> 14.20 by 0.25
    for k, it in enumerate(res.iterations):  # one CalcStep per iteration
        assert t.get(f"M6.ITER.{k:02d}").value == pytest.approx(it["Dr_m"])
    assert t.get("M6.ITER.27").note == "fails: ACC2 FULL: pressure, eccentricity"
    assert t.get("M6.ITER.28").note == "all combinations OK"
    assert t.get("M6.ITER.Dr").value == pytest.approx(14.20)


def test_soil_table_hand(demo, geo_loads):
    res, t = demo
    _, loads = geo_loads
    # raft: 25 * pi * 14.2^2/4 * 0.8 = 3167.4 ; soil: 18 * pi (14.2^2 - 3.6^2)/4 * 1.2 = 3200.9
    assert t.get("M6.RAFT.W").value == pytest.approx(3167.4, rel=REL)
    assert t.get("M6.RAFT.W_soil").value == pytest.approx(3200.9, rel=REL)
    # ELS2 EMPTY (empty + wind): N = 2282.5 + 6368.3 = 8650.8 ; M = 563.9 + 35.94 * 0.8 = 592.7
    p = "M6.SOIL.ELS2.EMPTY"
    assert t.get(f"{p}.N").value == pytest.approx(8650.8, rel=REL)
    assert t.get(f"{p}.M").value == pytest.approx(592.7, rel=REL)
    # A = 158.37 m2, W = pi 14.2^3 / 32 = 281.10 m3 : 54.62 +/- 2.108
    assert t.get(f"{p}.s_max").value == pytest.approx(56.73, rel=REL)
    assert t.get(f"{p}.s_min").value == pytest.approx(52.52, rel=REL)
    assert t.get(f"{p}.s_34").value == pytest.approx(55.68, rel=REL)
    assert t.get(f"{p}.e").value == pytest.approx(0.0685, rel=REL)
    # overturning FS = 8650.8 * 7.1 / 592.7 = 103.6 ; sliding 0.5 * 8650.8 / 35.94 = 120.4
    assert t.get("M6.STAB.ELS2.EMPTY.FS_o").value == pytest.approx(103.6, rel=REL)
    assert t.get("M6.STAB.ELS2.EMPTY.FS_s").value == pytest.approx(120.4, rel=REL)
    assert t.get("M6.STAB.ELS2.EMPTY.check_FS_o").ok
    # ACC2 FULL (0.8 G): N = N_sb + 0.8 * 6368.3 ; e <= 14.2 / 8 = 1.775 and s_min >= 0
    c = _comb(loads, "ACC2", "FULL")
    n = c.N_shaft_base_kn + 0.8 * 6368.3
    m = c.M_shaft_base_knm + c.V_shaft_base_kn * 0.8
    assert t.get("M6.SOIL.ACC2.FULL.N").value == pytest.approx(n, rel=REL)
    assert t.get("M6.SOIL.ACC2.FULL.s_min").value == pytest.approx(n / 158.37 - m / 281.10, abs=0.5)
    assert t.get("M6.SOIL.ACC2.FULL.check_e").check.rhs == pytest.approx(1.775)
    assert t.get("M6.SOIL.ACC2.FULL.check_uplift").ok
    assert t.get("M6.STAB.overturning").ok and t.get("M6.STAB.sliding").ok
    assert _row(res, "ELU1", "FULL").fs_overturning is None  # ELU not a stability type
    assert all(r.q_allowed_kpa == pytest.approx(200.0) for r in res.rows)  # spec: q_adm


def test_uplift_option_effective_area(geo_loads):
    g, loads = geo_loads
    fc = copy.deepcopy(load_config("foundation"))
    fc["uplift_allowed"]["ACC"] = True
    fc["core_ratio"]["ACC"] = 0.25
    res, steps = m6.run(g, loads, 200.0, cfgs={"foundation": fc})
    t = Trace()
    t.add(*steps)
    assert res.raft_d_m == pytest.approx(10.45)  # partial uplift accepted for ACC
    r = _row(res, "ACC2", "FULL")
    assert r.sigma_min_kpa < 0
    a_eff = m6.effective_area_circle(10.45 / 2, r.e_m)
    assert r.sigma_ref_kpa == pytest.approx(r.N_kn / a_eff, rel=1e-9)
    assert "M6.SOIL.ACC2.FULL.check_uplift" not in t
    assert "EC7" in t.get("M6.SOIL.ACC2.FULL.check_pressure").note


def test_punching_hand(demo, geo_loads):
    res, t = demo
    _, loads = geo_loads
    nu = max(c.N_shaft_base_kn for c in loads.combinations if c.type == "ELU")
    assert t.get("M6.PUNCH.Nu").value == pytest.approx(nu)  # shaft only, no raft / soil
    # uc = pi (3.6 + 0.8) + pi (3.1 - 0.8) = 21.05 m ; A_c = pi/4 (4.4^2 - 2.3^2) = 11.05 m2
    assert t.get("M6.PUNCH.uc").value == pytest.approx(21.05, rel=REL)
    assert t.get("M6.PUNCH.A_c").value == pytest.approx(11.05, rel=REL)
    p_net = t.get("M6.PUNCH.p_net").value
    assert t.get("M6.PUNCH.Qu").value == pytest.approx(nu - p_net * 11.05, rel=REL)
    # Q_lim = 0.045 * 21.05 * 0.8 * 25000 / 1.5 = 12630 kN
    assert t.get("M6.PUNCH.Q_lim").value == pytest.approx(12630, rel=REL)
    for sid in ("SOIL.check_pressure", "SOIL.check_e", "STAB.overturning", "STAB.sliding",
                "PUNCH.check", "RAFT.check_tau"):  # fmt: skip
        assert t.get(f"M6.{sid}").ok, sid
    assert res.all_ok and res.steel_kg > 0


def test_raft_steel_plate_on_shaft(demo):
    res, t = demo
    s34 = max(r.sigma_34_kpa for r in res.rows if r.type == "ELU")
    # p_in = s34 - 1.35 * 25 * 0.8 = s34 - 27.0 ; p_out = s34 - 1.35 (20 + 18 * 1.2) = s34 - 56.16
    assert t.get("M6.RAFT.p_in_u").value == pytest.approx(s34 - 27.0, rel=REL)
    assert t.get("M6.RAFT.p_out_u").value == pytest.approx(s34 - 56.16, rel=REL)
    assert s34 == pytest.approx(83.94, rel=REL)
    # ring support b = 1.675, a = 7.1: FD check Mr(b) = -427.55, Mr(0) = -397.57 (bottom face)
    assert t.get("M6.RAFT.Mrb_u").value == pytest.approx(-427.55, rel=REL)
    assert t.get("M6.RAFT.Mr0_u").value == pytest.approx(-397.57, rel=REL)
    assert t.get("M6.RAFT.M_sup_u").value == pytest.approx(427.55, rel=REL)
    # inner panel SS: 3 * 56.94 * 1.675^2 / 16 = 29.95 (top face)
    assert t.get("M6.RAFT.M_span_u").value == pytest.approx(29.95, rel=REL)
    # review C7: design moment = max(ELU, ACC * fsu / fsu_acc), fsu = 400 / 1.15, fsu_acc = 400
    m_acc = t.get("M6.RAFT.ACC.M_sup_u").value
    m_d = max(427.55, m_acc * (400 / 1.15) / 400)
    assert t.get("M6.RAFT.Mu_sup").value == pytest.approx(m_d, rel=REL)
    # mu = Mu / (0.74^2 * 14167) (0.0551 for the ELU moment alone) ; shear below: ELU
    assert t.get("M6.RAFT.bot.mu").value == pytest.approx(m_d / (0.74**2 * 14167), rel=REL)
    # shear (27.78 * (50.41 - 2.806) / 2) / 1.675
    assert t.get("M6.RAFT.V_u").value == pytest.approx(394.7, rel=REL)
    assert t.get("M6.RAFT.tau").value == pytest.approx(533.4, rel=REL)  # 394.7 / 0.74
    assert {s.element for s in res.steel} == {"raft (bottom face)", "raft (top face)"}


def test_soft_soil_needs_bigger_raft(geo_loads, no_uplift_foundation):
    g, loads = geo_loads
    res, _ = m6.run(g, loads, 100.0, cfgs={"foundation": no_uplift_foundation})  # 1 bar
    assert res.converged and res.raft_d_m >= 14.20


def test_not_converged_is_reported(geo_loads):
    g, loads = geo_loads
    fc = copy.deepcopy(load_config("foundation"))
    fc["max_dr_iterations"] = 2
    res, t = m6.run(g, loads, 200.0, cfgs={"foundation": fc})
    assert not res.converged and not res.all_ok
    assert len(res.iterations) == 3


def test_stabilising_moment(demo):
    """M_stab = N Dr / 2 about the raft edge, only where overturning is checked; FS = M_stab / M."""
    res, t = demo
    r = _row(res, "ACC2", "FULL")
    assert r.m_stab_knm == pytest.approx(r.N_kn * 14.20 / 2, rel=REL)
    assert r.fs_overturning == pytest.approx(r.m_stab_knm / r.M_knm)
    assert t.get("M6.STAB.ACC2.FULL.M_stab").value == pytest.approx(r.m_stab_knm)
    assert _row(res, "ELU2", "FULL").m_stab_knm is None
