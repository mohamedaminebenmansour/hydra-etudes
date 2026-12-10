"""Rectangular tank on a slope or on rock (reservoir plan R8), hand values.

Tank 10 x 6 m inside, Hw 3.5 m, 1 cell, walls 0.25 m, raft 0.35 m (overhang 0.30 m), roof 0.20 m,
H = 3.80 m, phi 30 deg, gamma_s 18 kN/m3, q 10 kPa (rect_tank.yaml defaults, DEMO).
Ground rising at 8 deg along y, raft top 1.50 m below the ground at the tank centre:
  L_s = 6 + 2 * 0.25 = 6.5 m, W = 10.5 m, dz = 6.5 tan 8 = 0.91352 m
  h_up = 1.5 + 0.45676 = 1.95676 m, g_down = 1.04324 m
  K0b = 0.5 (1 + sin 8) = 0.569587
  P_up = (0.569587 * 18 * 1.95676^2 / 2 + 0.569587 * 10 * 1.95676) * 10.5 = 323.12 kN
  P_down = 0.5 * 18 * 1.04324^2 / 2 * 10.5 = 51.42 kN;  H = 323.12 - 0.5 * 51.42 = 297.41 kN
  Vc = 31.35 + 27.5835 + 13.65 = 72.5835 m3, W = 25 Vc = 1814.59 kN
  mu = tan(0.667 * 30) = 0.36418, FS = mu W / H = 2.222
Rock 1.60 m below the ground at the centre: excavation 1.85 m at the centre, 2.3068 uphill,
1.3932 downhill -> share on rock (2.3068 - 1.6) / 0.91352 = 0.7737, mean depth in rock
0.7068^2 / (2 * 0.91352) = 0.27342 m, A_r = 7.1 * 11.1 = 78.81 m2 -> V_rock = 21.55 m3.
"""

import math

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir.rect import (
    RectTankInput,
    SiteInput,
    design,
    site_run,
    uphill_input,
)
from hydra_etudes.m12_reservoir.rect.site import rock_share
from hydra_etudes.m12_reservoir.scene import rect_study
from hydra_etudes.trace import Trace

REL = 0.01
RC = load_config("rect_tank")
SLOPE = SiteInput(slope_deg=8.0, slope_axis="y")


@pytest.fixture(scope="module")
def tank():
    inp = uphill_input(RectTankInput(L_m=10, B_m=6, Hw_m=3.5, n_cells=1), SLOPE, RC["defaults"])
    t, steps = design(inp)
    return t, Trace(steps=steps)


def test_uphill_input_and_sloping_k0(tank):
    t, tr = tank
    assert t.inp.buried_depth_m == pytest.approx(1.95676, rel=REL)
    assert t.K0 == pytest.approx(0.569587, rel=REL)
    assert "beta" in tr.get("M12.RECT.K0").formula
    assert t.concrete_m3 == pytest.approx(72.5835, rel=REL)


def test_slope_sliding_by_hand(tank):
    t, _ = tank
    r, steps = site_run(t, SLOPE, 1.5)
    tr = Trace(steps=steps)
    assert r.geometry.dz_m == pytest.approx(0.91352, rel=REL)
    assert r.geometry.h_up_m == pytest.approx(1.95676, rel=REL)
    assert r.geometry.g_down_m == pytest.approx(1.04324, rel=REL)
    assert tr.get("M12.SITE.P_up").value == pytest.approx(323.12, rel=REL)
    assert tr.get("M12.SITE.P_down").value == pytest.approx(51.42, rel=REL)
    assert tr.get("M12.SITE.H").value == pytest.approx(297.41, rel=REL)
    assert tr.get("M12.SITE.W").value == pytest.approx(1814.59, rel=REL)
    assert tr.get("M12.SITE.mu").value == pytest.approx(math.tan(math.radians(20.01)), rel=REL)
    assert r.fs_sliding == pytest.approx(2.222, rel=REL)
    assert r.founding == "soil" and r.all_ok
    assert "M12.SITE.cut" in tr and r.lean_concrete_m3 == 0
    assert r.drain_m == pytest.approx(12.5) and r.drain_gravel_m3 == pytest.approx(
        0.40 * 1.95676 * 12.5, rel=REL
    )


def test_rock_under_part_of_the_raft(tank):
    t, _ = tank
    r, steps = site_run(t, SiteInput(slope_deg=8.0, rock_depth_m=1.6), 1.5)
    tr = Trace(steps=steps)
    assert r.founding == "mixed"
    assert r.rock_share == pytest.approx(0.7737, rel=REL)
    assert r.rock_excavation_m3 == pytest.approx(21.55, rel=REL)
    assert r.excavation_m3 == pytest.approx(78.81 * 1.85, rel=REL)
    assert tr.get("M12.SITE.tilt").value == pytest.approx(t.settlement_m / 6.5, rel=REL)
    assert not tr.get("M12.SITE.check_tilt").check.ok  # 17.8 mm over 6.5 m > 1/500
    assert tr.get("M12.SITE.check_rock_q").check.ok


def test_rock_share_cases():
    assert rock_share(1.0, 2.0, 0.5) == (1.0, pytest.approx(1.0))
    assert rock_share(1.0, 2.0, 3.0) == (0.0, 0.0)
    share, mean = rock_share(1.0, 2.0, 1.5)
    assert share == pytest.approx(0.5) and mean == pytest.approx(0.125)


def test_steep_slope_needs_lean_concrete(tank):
    # beta 25 deg, d 0.5 m: dz = 6.5 tan 25 = 3.0310, g_down = 0.5 - 1.5155 = -1.0155 m,
    # f = 1.0155 - 0.35 = 0.6655 m, V = 0.6655^2 / (2 tan 25) * (10.5 + 0.6) = 5.271 m3
    t, _ = tank
    r, steps = site_run(t, SiteInput(slope_deg=25.0), 0.5)
    tr = Trace(steps=steps)
    assert tr.get("M12.SITE.fill").value == pytest.approx(0.6655, rel=REL)
    assert r.lean_concrete_m3 == pytest.approx(5.271, rel=REL)


def test_slope_steeper_than_phi_fails(tank):
    t, _ = tank
    r, steps = site_run(t, SiteInput(slope_deg=35.0), 2.0)
    assert not Trace(steps=steps).get("M12.SITE.check_beta").check.ok and not r.all_ok


def test_flat_dry_site_has_no_drain(tank):
    t, _ = tank
    flat = t.inp.model_copy(update={"groundwater_depth_m": None})
    r, steps = site_run(t.model_copy(update={"inp": flat}), SiteInput(), 1.5)
    ids = {s.id for s in steps}
    assert r.drain_m == 0 and "M12.SITE.drain_L" not in ids and "M12.SITE.check_beta" not in ids


def test_demo_scene_draws_the_slope():
    d = rect_study.demo_contract()
    parts = {p["id"]: p for p in d["scene"]["parts"]}
    g = parts["ground"]["points"]
    # ground corners at y = -5.5 and y = 7.5: 13 m apart along the 8 deg slope
    assert g[2][2] - g[1][2] == pytest.approx(13 * math.tan(math.radians(8)), rel=REL)
    drain = parts["drain_up"]
    assert drain["min"][1] == pytest.approx(6.25) and drain["size"][1] == pytest.approx(0.40)
    assert d["summary"]["site"]["fs_sliding"] > 1.5
    assert d["meta"]["missing_sources"] == []
