"""Design loop M2 -> M6: convergence, resizing on a failed check, iteration record."""

import copy

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

REL = 0.01
DEMO = m2.GeometryInput(V_m3=100, tower_height_m=20)



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def demo(no_uplift_foundation):
    cfgs = {"foundation": no_uplift_foundation}  # pinned: hand values without uplift
    return dl.design_structure(DEMO, ag_g=0.15, soil_class="B", q_adm_kpa=200, cfgs=cfgs)


def test_demo_converges_and_feeds_raft_back(demo):
    assert demo.converged
    assert len(demo.iterations) == 2
    assert demo.iterations[0].changes == {"raft_d_m": pytest.approx(14.20)}
    assert demo.iterations[1].dimensions["raft_d_m"] == pytest.approx(14.20)
    assert demo.geometry.raft_d_m == pytest.approx(14.20)  # final M2/M3 weigh the final raft


def test_raft_diameter_hand(demo):
    """Dr governed by ACC2 FULL, e <= Dr/8 (no uplift), Dr_0 = 7.20 m, step 0.25 m.

    N(Dr) = N_sb + f_G (W_r + W_s)
          = 2581.6 + 0.8 [25 pi Dr^2/4 * 0.8 + 18 pi (Dr^2 - 3.6^2)/4 * (2.0 - 0.8)]
          = 2405.7 + 26.138 Dr^2
    M = M_sb + V t_r = 12894.7 + 566.2 * 0.8 = 13347.7 kNm (independent of Dr)
    e <= Dr/8  <=>  Dr N(Dr) >= 8 M = 106 782
      Dr = 13.95: 13.95 * (2405.7 + 26.138 * 194.60) = 104 516 < 106 782 -> fails
      Dr = 14.20: 14.20 * (2405.7 + 26.138 * 201.64) = 109 002 >= 106 782 -> OK
    """
    t = Trace()
    t.add(*demo.steps)

    def n_hand(dr):
        return 2405.7 + 26.138 * dr**2

    m_hand = 12894.7 + 566.2 * 0.8
    assert 13.95 * n_hand(13.95) < 8 * m_hand <= 14.20 * n_hand(14.20)
    assert t.get("M6.SOIL.ACC2.FULL.N").value == pytest.approx(n_hand(14.20), rel=REL)
    assert t.get("M6.SOIL.ACC2.FULL.M").value == pytest.approx(m_hand, rel=REL)
    # e = 13347.7 / 7676.2 = 1.739 m <= 14.20 / 8 = 1.775 m
    assert t.get("M6.SOIL.ACC2.FULL.e").value == pytest.approx(1.739, rel=REL)
    assert t.get("M6.SOIL.check_e").check.rhs == pytest.approx(1.775, rel=REL)
    assert demo.geometry.raft_d_m == pytest.approx(14.20)


def test_final_run_has_full_m4(demo):
    assert demo.structure.fe_max_diff_pct is not None and demo.structure.fe_max_diff_pct < 1.0
    assert demo.structure.T_fe_full_s is not None


@pytest.mark.timing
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
    # hand: T_ser band 1 = 106.5 kN/m, n = 15, limit 0.2 * 2.1 = 0.42 MPa = 420 kPa
    #   e = 0.20: As_prov 11.0 cm2/m -> sigma_b = 106.5 / (0.20 + 15 * 0.00110) = 491.9 > 420
    #   e = 0.25: As_min = 0.25 * 2.1 / 400 = 13.1 cm2 -> 2 x 9 HA10 = 14.14 cm2/m
    #             sigma_b = 106.5 / (0.25 + 15 * 0.001414) = 392.7 <= 420
    assert 106.5 / (0.20 + 15 * 0.00110) > 420 >= 106.5 / (0.25 + 15 * 0.001414)
    t = Trace()
    t.add(*r.steps)
    assert t.get("M5.WALL.B1.sigma_b").value == pytest.approx(392.7, rel=REL)
    assert t.get("M5.WALL.B1.check_watertight").check.rhs == pytest.approx(420.0, rel=REL)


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
