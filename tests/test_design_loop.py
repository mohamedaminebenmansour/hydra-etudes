"""Design loop M2 -> M6: convergence, resizing on a failed check, iteration record."""

import copy

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

DEMO = m2.GeometryInput(V_m3=100, tower_height_m=20)


@pytest.fixture(scope="module")
def demo():
    return dl.design_structure(DEMO, ag_g=0.15, soil_class="B", q_adm_kpa=200)


def test_demo_converges_and_feeds_raft_back(demo):
    assert demo.converged
    assert len(demo.iterations) == 2
    assert demo.iterations[0].changes == {"raft_d_m": pytest.approx(14.20)}
    assert demo.iterations[1].dimensions["raft_d_m"] == pytest.approx(14.20)
    assert demo.geometry.raft_d_m == pytest.approx(14.20)  # final M2/M3 weigh the final raft


def test_final_run_has_full_m4(demo):
    assert demo.structure.fe_max_diff_pct is not None and demo.structure.fe_max_diff_pct < 1.0
    assert demo.structure.T_fe_full_s is not None


def test_steps_and_runtime(demo):
    t = Trace()
    t.add(*demo.steps)  # unique ids across M2..M6 + LOOP
    assert t.modules() == ["M2", "M3", "M4", "M5", "M6", "LOOP"]
    assert "converged after 2 iteration(s)" in t.get("LOOP.result").value
    assert "failing: none" in t.get("LOOP.iter2").value
    assert not t.failed_checks()
    assert demo.runtime_s < 10.0


def test_failed_check_increases_dimension():
    rc = copy.deepcopy(load_config("rc_design"))
    rc["watertightness"]["k_ft28"] = 0.2  # sigma_b limit 0.42 MPa: band 1 fails at e = 0.20
    r = dl.design_structure(DEMO, ag_g=0.15, q_adm_kpa=200, cfgs={"rc_design": rc})
    first = r.iterations[0]
    assert "M5.WALL.B1.check_watertight" in first.failing
    assert first.changes["e_wall_m"] == pytest.approx(0.25)
    assert r.converged and r.geometry.e_wall_m == pytest.approx(0.25)


def test_max_iterations_and_unmapped_failure():
    rc = copy.deepcopy(load_config("rc_design"))
    rc["watertightness"]["k_ft28"] = 0.01  # impossible: the wall keeps thickening
    rc["design_loop"]["max_iterations"] = 3
    r = dl.design_structure(DEMO, q_adm_kpa=200, cfgs={"rc_design": rc})
    assert not r.converged and len(r.iterations) == 3
    assert r.geometry.e_wall_m == pytest.approx(0.35)  # 0.20 + 3 steps of 0.05
    t = Trace()
    t.add(*r.steps)
    assert "NOT converged" in t.get("LOOP.result").value
