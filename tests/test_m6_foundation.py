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


@pytest.fixture(scope="module")
def geo_loads():
    g, _ = m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20))
    loads, _ = m3.run(g, ag_g=0.15, soil_class="B")
    return g, loads


@pytest.fixture(scope="module")
def demo(geo_loads):
    g, loads = geo_loads
    res, steps = m6.run(g, loads, 200.0)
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


def test_iterations(demo):
    res, t = demo
    assert res.converged and res.raft_d_m == pytest.approx(10.45)
    assert res.iterations[0]["Dr_m"] == pytest.approx(7.20)
    assert "ACC2 FULL" in res.iterations[0]["failing"]
    assert res.iterations[-1]["failing"] == []
    assert len(res.iterations) == 14  # 7.20 -> 10.45 by 0.25
    assert "Dr = 7.20 m: fails" in t.get("M6.ITER.Dr").note


def test_soil_table_hand(demo):
    res, _ = demo
    # raft: 25 * pi * 10.45^2/4 * 0.8 = 1715.3 ; soil: 18 * pi (10.45^2 - 3.6^2)/4 * 1.2 = 1632.7
    assert res.W_raft_kn == pytest.approx(1715.3, rel=REL)
    assert res.W_soil_kn == pytest.approx(1632.7, rel=REL)
    r = _row(res, "ELS2", "EMPTY")
    assert r.N_kn == pytest.approx(2282.5 + 1715.3 + 1632.7, rel=REL)
    assert r.M_knm == pytest.approx(563.9 + 35.94 * 0.8, rel=REL)  # M + V t_r
    a, w = math.pi * 10.45**2 / 4, math.pi * 10.45**3 / 32
    assert r.sigma_max_kpa == pytest.approx(r.N_kn / a + r.M_knm / w, rel=1e-9)
    assert r.sigma_34_kpa == pytest.approx((3 * r.sigma_max_kpa + r.sigma_min_kpa) / 4)
    assert r.fs_overturning == pytest.approx(r.N_kn * 10.45 / 2 / r.M_knm)
    assert r.fs_sliding == pytest.approx(0.5 * r.N_kn / r.V_kn)
    assert _row(res, "ELU1", "FULL").fs_overturning is None  # ELU not a stability type


def test_accidental_uplift_effective_area(demo):
    res, _ = demo
    r = _row(res, "ACC2", "FULL")
    assert r.sigma_min_kpa < 0  # partial uplift, accepted for ACC
    a_eff = m6.effective_area_circle(10.45 / 2, r.e_m)
    assert r.sigma_ref_kpa == pytest.approx(r.N_kn / a_eff, rel=1e-9)
    assert r.e_m <= 0.25 * 10.45  # governing eccentricity limit for ACC
    assert r.q_allowed_kpa == pytest.approx(1.5 * 200)


def test_checks_and_punching(demo):
    res, t = demo
    for sid in ("SOIL.check_pressure", "SOIL.check_e", "STAB.overturning", "STAB.sliding",
                "PUNCH.check"):  # fmt: skip
        assert t.get(f"M6.{sid}").ok, sid
    # Q_lim = 0.045 * pi * (3.6 + 0.8) * 0.8 * 25000 / 1.5 = 8293.8 kN
    assert t.get("M6.PUNCH.Q_lim").value == pytest.approx(8293.8, rel=REL)
    assert res.all_ok and res.steel_kg > 0


def test_raft_steel(demo):
    res, t = demo
    # overhang c = (10.45 - 3.6)/2 = 3.425 ; Mu = pu c^2 / 2
    pu = t.get("M6.RAFT.p_u").value
    assert t.get("M6.RAFT.Mu_out").value == pytest.approx(pu * 3.425**2 / 2, rel=1e-9)
    assert {s.element for s in res.steel} == {"raft (bottom face)", "raft (top face)"}


def test_soft_soil_needs_bigger_raft(geo_loads):
    g, loads = geo_loads
    res, _ = m6.run(g, loads, 100.0)  # 1 bar
    assert res.converged and res.raft_d_m > 10.45


def test_not_converged_is_reported(geo_loads):
    g, loads = geo_loads
    fc = copy.deepcopy(load_config("foundation"))
    fc["max_dr_iterations"] = 2
    res, t = m6.run(g, loads, 200.0, cfgs={"foundation": fc})
    assert not res.converged and not res.all_ok
    assert len(res.iterations) == 3
