"""M1b EPANET — Part A (Net1 validation) and Part B (demo village from the M1 demo case).

Hand values (demo case of test_m1_hydraulics, config DEMO values):
  M2 geometry of V = 100 m3 (ratio method): D = 6.00 m, Hw = 3.55 m -> D_tank 6.00, Hw 3.55
  Q_village = Qmoy_j / 86400 = 492.24 / 86400 = 0.005697 m3/s
  pump: H_src = 100 - 20 = 80 m ; dH_in (H-W, L 500, Q 8.888 L/s, C 130, D 0.125) = 2.571 m
        H = CTP - H_src + dH_in + margin = 123.55 - 80 + 2.571 + 5 = 51.12 m
  pattern lt_10k: peak 7 % at 12 h -> multiplier 7*24/100 = 1.68 ; min 1 % at 0 h -> 0.24
  MAIN flow at peak = 0.005697 * 1.68 = 9.571 L/s ; node demand = 9.571 / 16 = 0.598 L/s
  MAIN head loss (fonte DN150, D 0.150, C 130, H-W):
        j = 10.67 * 0.009571^1.852 / (130^1.852 * 0.150^4.87)
          = 10.67 * 1.823e-4 / (8195 * 9.735e-5) = 2.438e-3 m/m = 2.44 m/km
        dH_MAIN = 2.438e-3 * 300 = 0.731 m ; head N11 = H_tank(12 h) - 0.731
"""

import copy

import pytest

from hydra_etudes import m1_hydraulics as m1
from hydra_etudes import m1b_epanet as m1b
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config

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
)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("epanet")
    res, steps = m1b.run_demo(DEMO, out_dir=out)
    return res, {s.id: s for s in steps}, out


# --- Part A ------------------------------------------------------------------


@pytest.mark.timing
def test_net1_validation():
    v = m1b.validate_network("Net1", 24, 3600)
    assert v.simulation_runs and v.error == ""
    assert v.tank_level_max_abs_diff_m <= 0.10
    assert v.junction_pressure_max_abs_diff_m <= 0.50
    assert v.runtime_s < 3.0


def test_validation_reports_errors_instead_of_raising():
    v = m1b.validate_network("NoSuchNetwork")
    assert not v.simulation_runs and v.error


# --- Part B ------------------------------------------------------------------


def test_model_steps_hand_values(demo):
    _, s, _ = demo
    assert s["M1b.EPA.D_tank"].value == pytest.approx(6.00, rel=REL)
    assert s["M1b.EPA.Hw_tank"].value == pytest.approx(3.55, rel=REL)
    assert s["M1b.EPA.D_tank"].inputs == {"D_M2": 6.0}
    assert s["M1b.EPA.Q_village"].value == pytest.approx(0.005697, rel=REL)
    assert s["M1b.EPA.pump_H"].value == pytest.approx(51.12, rel=REL)
    assert all(x.section == "3.9" and x.module == "M1b" for x in s.values())


def test_peak_and_min_hours_and_demands(demo):
    r, _, _ = demo
    assert r.peak_hour == 12.0 and r.min_hour == 0.0
    assert r.n_junctions == 16 and len(r.nodes_peak) == 16 and len(r.nodes_min) == 16
    main = next(lk for lk in r.links_peak if lk.id == "MAIN")
    assert main.flow_l_s == pytest.approx(9.571, rel=REL)
    for n in r.nodes_peak:
        assert n.demand_l_s == pytest.approx(0.598, rel=REL)
        assert n.pressure_m == pytest.approx(n.head_m - n.elevation_m, abs=1e-3)
    assert r.nodes_min[0].demand_l_s == pytest.approx(0.598 * 0.24 / 1.68, rel=REL)


def test_critical_node_and_checks(demo):
    r, s, _ = demo
    # far corner N44 is the critical user (highest ground, furthest from the tank)
    assert r.worst_pressure_node == "N44"
    assert next(n for n in r.nodes_peak if n.id == "N44").elevation_m == pytest.approx(105.0)
    assert r.p_min_m == pytest.approx(10.0) and r.p_max_m == pytest.approx(60.0)
    checks = [x for x in s.values() if x.check is not None]
    assert {x.id for x in checks} == {
        "M1b.EPA.check_Pmin",
        "M1b.EPA.check_Pmax",
        "M1b.EPA.check_Vmax",
        "M1b.EPA.check_tank_empty",
        "M1b.EPA.check_tank_overflow",
    }
    assert all(x.ok for x in checks)  # demo network is fine with DEMO values
    assert "N44" in s["M1b.EPA.check_Pmin"].note


def test_tank_series_and_controls(demo):
    r, _, _ = demo
    assert len(r.tank_level_series) == 25  # 0..24 h
    assert r.tank_level_series[0][1] == pytest.approx(0.5 * 3.55, rel=REL)  # init 0.5 Hw
    assert 0.05 <= r.tank_level_min_m and r.tank_level_max_m <= 3.55 - 0.05
    # level switches keep the tank below the stop level (0.95 Hw)
    assert r.tank_level_max_m <= 0.95 * 3.55 + 1e-6


def test_link_table(demo):
    r, _, _ = demo
    ids = {lk.id for lk in r.links_peak}
    assert {"INLET", "MAIN", "H11", "V11"} <= ids and len(ids) == 2 + 24  # 4x4 grid = 24 pipes
    assert all(lk.DN_mm >= 90 for lk in r.links_peak)
    inlet = next(lk for lk in r.links_peak if lk.id == "INLET")
    assert inlet.DN_mm == 125 and inlet.material == "fonte"  # from M1 inlet pipe


def test_files(demo):
    r, _, out = demo
    assert set(r.files) == {"inp", "tank_level", "pressure_range", "network_pressure"}
    for key in ("tank_level", "pressure_range", "network_pressure"):
        with open(r.files[key], "rb") as f:
            assert f.read(8) == b"\x89PNG\r\n\x1a\n"
    inp = (out / "demo_village.inp").read_text()
    assert "LPS" in inp  # SI units, not the GPM default
    assert "Pump PUMP Closed IF Tank TANK above 3.37" in inp  # 0.95 * 3.55 m, in metres


@pytest.mark.timing
def test_runtime(demo):
    assert demo[0].runtime_s < 3.0


def test_gravity_source_and_partial_pumping():
    ecfg = copy.deepcopy(load_config("epanet"))
    ecfg["source"]["type"] = "gravity"
    r, steps = m1b.run_demo(DEMO, ecfg=ecfg)
    assert r.source_type == "gravity" and r.pump_head_m is None
    assert not any(x.id == "M1b.EPA.pump_H" for x in steps)
    assert r.files == {}  # no out_dir -> no files
    r2, _ = m1b.run_demo(DEMO.model_copy(update={"pumping_hours": 20}))
    assert r2.pump_head_m is not None and len(r2.tank_level_series) == 25


def test_72h_option():
    ecfg = copy.deepcopy(load_config("epanet"))
    ecfg["duration_h"] = 72
    r, _ = m1b.run_demo(DEMO, ecfg=ecfg)
    assert len(r.tank_level_series) == 73 and r.duration_h == 72


def test_needs_levels():
    with pytest.raises(ValueError, match="levels"):
        m1b.run_demo(m1.HydraulicsInput(P0=2500))


def test_main_head_loss_hand(demo):
    r, _, _ = demo
    main = next(lk for lk in r.links_peak if lk.id == "MAIN")
    assert main.DN_mm == 150 and main.length_m == 300.0
    assert main.headloss_m_per_km == pytest.approx(2.44, rel=REL)
    n11 = next(n for n in r.nodes_peak if n.id == "N11")
    h_tank = 120.0 + dict(r.tank_level_series)[r.peak_hour]  # Cr = 100 + 20
    assert n11.head_m == pytest.approx(h_tank - 0.731, abs=0.731 * REL)


def test_tank_level_steps_traced(demo):
    r, s, _ = demo
    lmin, lmax = s["M1b.EPA.L_min"], s["M1b.EPA.L_max"]
    levels = [lv for _, lv in r.tank_level_series]
    assert lmin.value == pytest.approx(min(levels), abs=1e-9) == r.tank_level_min_m
    assert lmax.value == pytest.approx(max(levels), abs=1e-9) == r.tank_level_max_m
    assert lmin.inputs["Cr"] == pytest.approx(120.0)
    assert s["M1b.EPA.check_tank_empty"].check.lhs == lmin.value
    assert s["M1b.EPA.check_tank_overflow"].check.rhs == pytest.approx(3.55 - 0.05)


def test_geometry_from_m2_passed_in():
    geo, _ = m2.run(m2.GeometryInput(D_m=7.0, Hw_m=3.0))
    r, steps = m1b.run_demo(DEMO, geo=geo)
    assert r.tank_diameter_m == 7.0 and r.Hw_m == 3.0
    assert r.tank_level_series[0][1] == pytest.approx(1.5)  # init 0.5 Hw


def test_grid_variation_factors_from_config():
    ecfg = copy.deepcopy(load_config("epanet"))
    ecfg["grid"]["variation_factors"] = [0.0] * 16
    r, _ = m1b.run_demo(DEMO, ecfg=ecfg)
    n11 = next(n for n in r.nodes_peak if n.id == "N11")
    assert n11.elevation_m == pytest.approx(105.0 - 5.0)  # crit - drop, no variation
    ecfg["grid"]["variation_factors"] = [0.0] * 15
    with pytest.raises(ValueError, match="variation_factors"):
        m1b.run_demo(DEMO, ecfg=ecfg)
