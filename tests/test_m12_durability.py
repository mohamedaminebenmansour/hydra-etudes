"""Durability and waterproofing checks (spec_M12 §1.3, V7 step N3): hand values, tolerance 1 %.
Demo tank 100 m3 (D 6.00 m, Hw 3.55 m, e 0.20 m, freeboard 0.30 m) on a shaft, on columns, on
the ground and semi-buried; M1 pipes of the demo project (inlet DN 80, outlet DN 100, overflow
DN 80, drain DN 150). No network."""

import math

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m1_hydraulics as m1
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import RESERVOIR_CONFIG_NAMES, load_config
from hydra_etudes.m12_reservoir import durability
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import Trace

pytestmark = pytest.mark.slow  # heavy module fixtures: runs at R10 / full suite

PI = math.pi
REL = 0.01
DEMO = load_config("ui_fr")["demo_project"]
DC = load_config("durability")
G = 9.81
# hand values of the demo tank
L_RING = PI * (6.0 + 0.20)  # 19.478 m
Q_IN = 0.0032001667  # M1 inlet: Qmax_j_tot / (24 x 3600)
Q_OVER = 0.6 * PI * 0.08**2 / 4 * math.sqrt(2 * G * 0.20)  # 0.0059743 m3/s (orifice governs)
S_TANK = PI * 6.0**2 / 4  # 28.274 m2
A_DRAIN = PI * 0.15**2 / 4


def t_drain(h0):
    return 2 * S_TANK * (math.sqrt(3.55 + h0) - math.sqrt(h0)) / (0.6 * A_DRAIN * math.sqrt(2 * G))


def ground_run(tank_type, **kw):
    return dl.design_structure(m2.GeometryInput(V_m3=100, support_type=tank_type, **kw),
                               ag_g=0.10, soil_class="B", q10_kpa=0.7, q_adm_kpa=200.0)  # fmt: skip


def crack_on(cls=1):
    c = load_config("durability")
    c["crack_control"]["enabled"] = True
    c["crack_control"]["tightness_class"] = cls
    return {"durability": c}


def trace_of(steps):
    t = Trace()
    t.add(*steps)
    return t



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def hyd():
    return m1.run(m1.HydraulicsInput.from_project(ProjectInput(**DEMO)))[0]


@pytest.fixture(scope="module")
def designs():
    return {
        "shaft": dl.design_for_project(ProjectInput(**DEMO)),
        "columns": dl.design_for_project(ProjectInput(**{**DEMO, "support_type": "columns"})),
        "ground": ground_run("ground"),
        "semi_buried": ground_run("semi_buried"),
    }


@pytest.fixture(scope="module")
def runs(designs, hyd):
    return {k: durability.run(d, hyd) for k, d in designs.items()}


# --------------------------------------------------------------------------- #
# Pure formulas
# --------------------------------------------------------------------------- #


def test_crack_width_hand():
    """EN 1992-1-1 7.3.4, band 1 of the demo wall: sigma_s = 106.5 / 1.0996e-3 = 96.86 MPa,
    rho = 0.5498e-3 / 0.10 = 0.005498, HA10, c = 4 - 0.5 = 3.5 cm, ft28 = 2.1 MPa.
    eps = max((96.86 - 0.4 x 2.1 / 0.005498 x 1.0349) / 2e5 < 0, 0.6 x 96.86 / 2e5 = 2.906e-4);
    sr = 3.4 x 0.035 + 0.8 x 1 x 0.425 x 0.010 / 0.005498 = 0.119 + 0.6184 = 0.7374 m;
    wk = 0.7374 x 2.906e-4 = 0.2143 mm."""
    cc = DC["crack_control"]
    eps, sr, wk = durability.crack_width(96.857, 0.010, 0.035, 0.0054978, 2.1, 200000.0, cc)
    assert eps == pytest.approx(2.906e-4, rel=REL)
    assert sr == pytest.approx(0.7374, rel=REL)
    assert wk == pytest.approx(2.143e-4, rel=REL)
    # first branch: (300 - 0.4 x 2.9 / 0.02 x (1 + 6.35 x 0.02)) / 2e5 = 234.63 / 2e5 = 1.1732e-3
    eps2, _, _ = durability.crack_width(300.0, 0.016, 0.04, 0.02, 2.9, 200000.0, cc)
    assert eps2 == pytest.approx(1.1732e-3, rel=REL)


def test_wk_limit_tightness_classes():
    """EN 1992-3 7.3.1(111), class 1: 0.2 mm at hD/h <= 5, 0.05 mm at >= 35, linear between:
    3.55 / 0.20 = 17.75 -> 0.2 - 0.15 x 12.75 / 30 = 0.13625 mm."""
    cc = dict(DC["crack_control"])
    assert durability.wk_limit(3.55, 0.20, cc) == pytest.approx(1.3625e-4, rel=REL)
    assert durability.wk_limit(0.5, 0.20, cc) == pytest.approx(2.0e-4, rel=REL)
    assert durability.wk_limit(10.0, 0.20, cc) == pytest.approx(0.5e-4, rel=REL)
    assert durability.wk_limit(3.55, 0.20, {**cc, "tightness_class": 0}) == pytest.approx(3e-4)
    assert durability.wk_limit(3.55, 0.20, {**cc, "tightness_class": 2}) is None


def test_drain_time_hand():
    """t = 2 S (sqrt(Hw + h0) - sqrt(h0)) / (Cd A sqrt(2 g)): 1204.0 x (4.8528 - 4.4721) = 458.4 s
    (elevated, h0 = 20 m); 1204.0 x (2.0125 - 0.7071) = 1571.7 s (ground, h0 = 0.5 m)."""
    assert durability.drain_time(S_TANK, A_DRAIN, 0.6, 3.55, 20.0, G) == pytest.approx(
        458.4, rel=REL
    )
    assert durability.drain_time(S_TANK, A_DRAIN, 0.6, 3.55, 0.5, G) == pytest.approx(
        1571.7, rel=REL
    )


# --------------------------------------------------------------------------- #
# The three types (four tanks)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("kind", ["shaft", "columns", "ground", "semi_buried"])
def test_common_items_hand(runs, kind):
    res, steps = runs[kind]
    t = trace_of(steps)  # unique ids
    assert all(s.id.startswith("M12.DUR.") and s.section.startswith("11.8") for s in steps)
    # overflow: h = 0.30 - 0.10 = 0.20 m; orifice 0.6 x pi 0.08^2 / 4 x sqrt(2 g 0.2) = 5.97e-3
    # m3/s < weir 1.84 x pi x 0.08 x 0.2^1.5 = 4.14e-2 m3/s; inlet 3.20e-3 m3/s
    assert res.overflow_capacity_m3_s == pytest.approx(Q_OVER, rel=REL)
    assert t.get("M12.DUR.OVER.Q_weir").value == pytest.approx(0.04136, rel=REL)
    assert res.inlet_max_m3_s == pytest.approx(Q_IN, rel=REL)
    assert t.get("M12.DUR.OVER.check").ok
    # waterstop: base, one lift (ceil(3.85 / 2) - 1 = 1), roof: 3 x pi x 6.20 = 58.43 m
    assert res.waterstop_total_m == pytest.approx(3 * L_RING, rel=REL)
    assert [j.count for j in res.joints] == [1, 1, 1]
    # puddle flanges: inlet DN 80, outlet DN 100, overflow DN 80, drain DN 150
    assert [(f.role, f.DN_mm) for f in res.puddle_flanges] == [
        ("inlet", 80),
        ("outlet", 100),
        ("overflow", 80),
        ("drain", 150),
    ]
    assert res.puddle_flange_count == 4
    # flat roof: screed 2 % >= 1.5 %; waterproofing pi x 6.60^2 / 4 = 34.21 m2
    assert t.get("M12.DUR.ROOF.check_slope").ok
    assert res.roof_waterproofing_m2 == pytest.approx(PI * 6.6**2 / 4, rel=REL)
    # ventilation: 2 x pi x 0.20^2 / 4 = 0.0628 m2
    assert res.vent_area_m2 == pytest.approx(0.06283, rel=REL)
    assert t.get("M12.DUR.VENT.check").ok
    # internal ladder: wall 3.85 + top ring 0.30 = 4.15 m
    assert res.ladder_inside_m == pytest.approx(4.15, rel=REL)
    assert t.get("M12.DUR.DRAIN.check").ok
    # rules recorded without a check (they appear in the note)
    for sid in (
        "M12.DUR.EXPO",
        "M12.DUR.FTP",
        "M12.DUR.CRACK",
        "M12.DUR.JOINT.J1",
        "M12.DUR.PIPE.drain",
        "M12.DUR.ACCESS.hatch",
        "M12.DUR.ACCESS.ladder",
    ):
        assert t.get(sid).check is None
    assert "toutes satisfaites" in t.get("M12.DUR.FTP").value
    assert not any(s.id.startswith("M12.DUR.CRACK.B") for s in steps)  # option OFF


def test_elevated_drain_and_ventilation_hand(runs):
    """h0 = tower height 20 m: t = 458.4 s; Q0 = 0.6 x A x sqrt(2 g 23.55) = 0.2279 m3/s governs
    the air flow: A_req = 0.2279 / 5 = 0.0456 m2 <= 0.0628 m2; outside ladder = 24.15 m."""
    for kind in ("shaft", "columns"):
        res, steps = runs[kind]
        t = trace_of(steps)
        assert res.drain_time_s == pytest.approx(t_drain(20.0), rel=REL)
        assert res.drain_time_s == pytest.approx(458.4, rel=REL)
        assert t.get("M12.DUR.DRAIN.Q0").value == pytest.approx(0.2279, rel=REL)
        assert t.get("M12.DUR.VENT.A_req").value == pytest.approx(0.04558, rel=REL)
        assert res.ladder_outside_m == pytest.approx(24.15, rel=REL)
        assert t.get("M12.DUR.JOINT.J1").title.endswith("voile – dalle de fond")


def test_ground_drain_and_ladders_hand(runs):
    """h0 = 0.5 m (config): t = 1571.7 s; outside ladder: ground 4.15 m, semi-buried
    4.15 - 2.00 = 2.15 m above the ground."""
    for kind, l_out in (("ground", 4.15), ("semi_buried", 2.15)):
        res, steps = runs[kind]
        assert res.drain_time_s == pytest.approx(t_drain(0.5), rel=REL)
        assert res.ladder_outside_m == pytest.approx(l_out, rel=REL)
        assert trace_of(steps).get("M12.DUR.JOINT.J1").title.endswith("voile – radier")
        assert res.all_ok, res.failing


def test_cover_checks_hand(runs):
    """Clear cover = axis distance - bar / 2. Shaft: bottom slab top face HA25 -> 0.040 - 0.0125
    = 0.0275 m < 0.030 m: FAILS (finding; the demo shaft study does not run this check).
    Columns: bottom slab HA20 -> 0.030 m >= 0.030; columns HA12 / beams HA16 -> 0.035 - 0.008
    = 0.027 >= 0.025. Raft HA14 -> 0.060 - 0.007 = 0.053 >= 0.050."""
    t = trace_of(runs["shaft"][1])
    assert t.get("M12.DUR.COVER.water").value == pytest.approx(0.0275, rel=REL)
    assert not t.get("M12.DUR.COVER.check_water").ok
    assert runs["shaft"][0].failing == ["M12.DUR.COVER.check_water"]
    assert t.get("M12.DUR.COVER.foundation").value == pytest.approx(0.053, rel=REL)
    tc = trace_of(runs["columns"][1])
    assert tc.get("M12.DUR.COVER.water").value == pytest.approx(0.030, rel=REL)
    assert tc.get("M12.DUR.COVER.other").value == pytest.approx(0.027, rel=REL)
    assert runs["columns"][0].all_ok


def test_columns_staging_reuses_n1(designs, runs):
    """Soft storey / buckling: the N1 checks of M4 (not repeated); bracing ring stiffness
    (I_b / L_b) / (I_c / l_c) = (0.3 x 0.5^3 / 12 / 3.20) / (pi 0.5^4 / 64 / 5.2875) = 1.683."""
    res, steps = runs["columns"]
    t = trace_of(steps)
    st = designs["columns"].structure
    k = t.get("M12.DUR.COL.K_ratio")
    assert k.check is None
    assert k.value == pytest.approx(st.panels[0].K_kn_m / st.panels[1].K_kn_m, rel=1e-9)
    assert t.get("M12.DUR.COL.buckling").check is None
    hand = (0.3 * 0.5**3 / 12 / 3.20) / (PI * 0.5**4 / 64 / 5.2875)
    for j in (1, 2, 3):
        assert t.get(f"M12.DUR.COL.brace_{j}").value == pytest.approx(hand, rel=REL)
        assert t.get(f"M12.DUR.COL.check_brace_{j}").ok
    # the columns checks are not in the other types
    assert not any(s.id.startswith("M12.DUR.COL") for s in runs["shaft"][1])
    n_checks = {k: sum(s.check is not None for s in v[1]) for k, v in runs.items()}
    assert n_checks == {"shaft": 7, "columns": 10, "ground": 7, "semi_buried": 7}


def test_crack_width_option(designs, hyd):
    """Option ON (class 1): band 1 wk = 0.214 mm > 0.136 mm fails; band 2 (hD 2.55 m):
    sigma = 76.5 / 1.0996e-3 = 69.57 MPa, wk = 0.7374 x 0.6 x 69.57 / 2e5 = 0.1539 mm <=
    0.2 - 0.15 x 7.75 / 30 = 0.1613 mm passes. Class 0: 0.3 mm, every band passes."""
    res, steps = durability.run(designs["ground"], hyd, cfgs=crack_on(1))
    t = trace_of(steps)
    assert res.crack_control
    assert t.get("M12.DUR.CRACK.B1.sigma_s").value == pytest.approx(96.86, rel=REL)
    assert t.get("M12.DUR.CRACK.B1.wk").value == pytest.approx(2.143e-4, rel=REL)
    assert t.get("M12.DUR.CRACK.B1.wk_lim").value == pytest.approx(1.3625e-4, rel=REL)
    assert not t.get("M12.DUR.CRACK.B1.check").ok
    assert t.get("M12.DUR.CRACK.B2.wk").value == pytest.approx(1.539e-4, rel=REL)
    assert t.get("M12.DUR.CRACK.B2.check").ok
    assert res.failing == ["M12.DUR.CRACK.B1.check"]
    res0, _ = durability.run(designs["ground"], hyd, cfgs=crack_on(0))
    assert res0.all_ok
    res2, steps2 = durability.run(designs["ground"], hyd, cfgs=crack_on(2))
    assert res2.all_ok and trace_of(steps2).get("M12.DUR.CRACK.B1").check is None


def test_two_cells_and_dome(hyd):
    """2 cells: partition on the raft (D = 6.00 m) and against the wall (2 x Hp = 7.70 m);
    8 puddle flanges; each cell drained alone (S / 2: t = 1571.7 / 2 = 785.9 s).
    Dome roof: mean slope f_d / R = 0.125 x 6.00 / 3.00 = 0.25; area 2 pi R_d f_d."""
    d = ground_run("ground", n_cells=2, roof_type="dome")
    res, steps = durability.run(d, hyd)
    t = trace_of(steps)
    lengths = {j.name: j.length_m for j in res.joints}
    assert lengths["cloison – radier"] == pytest.approx(6.0, rel=REL)
    assert lengths["cloison – voile"] == pytest.approx(2 * 3.85, rel=REL)
    assert res.waterstop_total_m == pytest.approx(3 * L_RING + 6.0 + 7.7, rel=REL)
    assert res.puddle_flange_count == 8
    assert res.drain_time_s == pytest.approx(t_drain(0.5) / 2, rel=REL)
    assert t.get("M12.DUR.ROOF.slope").value == pytest.approx(0.25, rel=REL)
    r_d = (3.0**2 + 0.75**2) / (2 * 0.75)
    assert res.roof_waterproofing_m2 == pytest.approx(2 * PI * r_d * 0.75, rel=REL)


def test_failing_items_follow_the_config(designs, hyd):
    """Small overflow head and a short drain limit make the checks fail (no hidden pass)."""
    c = load_config("durability")
    c["overflow"]["air_gap_m"] = 0.29  # h = 0.01 m: 0.6 x 5.03e-3 x 0.443 = 1.34e-3 < 3.20e-3
    h = load_config("hydraulics")
    h["drain_hours"] = 0.1  # 360 s < 458 s
    c["ventilation"]["n_vents"] = 1  # 0.0314 < 0.0456 m2
    res, _ = durability.run(designs["columns"], hyd, cfgs={"durability": c, "hydraulics": h})
    assert set(res.failing) == {"M12.DUR.OVER.check", "M12.DUR.DRAIN.check", "M12.DUR.VENT.check"}


def test_config_registered_and_on_by_default():
    assert "durability" in RESERVOIR_CONFIG_NAMES
    assert DC["crack_control"]["enabled"] is True  # review C9 (2026-12-10); off before
    assert DC["meta"]["status"] == "DEMO"


def test_demo_study_does_not_run_durability(designs):
    """The demo shaft study (design loop) records no durability step: its counts stay as before."""
    assert not any(s.id.startswith("M12.DUR") for s in designs["shaft"].steps)


def test_steps_go_to_the_note_section(runs):
    """Every step (rules included) lands in chapter 11, section 11.8.x of the note, with a label."""
    from hydra_etudes.m9_report import group_steps

    grouped = group_steps(runs["columns"][1])
    labels = load_config("outputs")["sections"]
    assert set(grouped) == {11}
    assert set(grouped[11]) == {f"11.8.{i}" for i in range(1, 7)}
    assert all(sec in labels for sec in grouped[11])
