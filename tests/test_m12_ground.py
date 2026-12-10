"""Ground / semi-buried circular tank (spec_M12 §1.2, V7 step N2): hand values, tolerance 1 %.
No PyNite (rigid tank on the ground), no network."""

import math

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import ground_design, ground_foundation
from hydra_etudes.trace import Trace
from hydra_etudes.validation_registry import get_adapter

PI = math.pi
REL = 0.01
GT = load_config("ground_tank")


def run(tank_type, **kw):
    """100 m3 (D 6.00 m, Hw 3.55 m, e 0.20 m) through the whole design loop, ag 0.10 g."""
    v = kw.pop("V_m3", 100)
    return dl.design_structure(
        m2.GeometryInput(V_m3=v, support_type=tank_type, **kw),
        ag_g=0.10,
        soil_class="B",
        q10_kpa=0.7,
        q_adm_kpa=200.0,
    )


def trace_of(study):
    t = Trace()
    t.add(*study.steps)
    return t


@pytest.fixture(scope="module")
def semi():
    return run("semi_buried")


@pytest.fixture(scope="module")
def ground():
    return run("ground")


# --------------------------------------------------------------------------- #
# ref_08 blocks
# --------------------------------------------------------------------------- #


def test_ref_08_ground_tank_hoop():
    """T = gamma_w Hw R = 10 x 4 x 5 = 200 kN/m; As = 200e3 / 164.97 / 100 = 12.12 cm2/m."""
    out, steps = ground_design.hoop_base(10.0, 4.0, 5.0, 164.97)
    assert out["T_base_kN_per_m"] == pytest.approx(200.0, rel=REL)
    assert out["As_cm2_per_m"] == pytest.approx(12.12, rel=REL)
    assert "M12.GRD.As_hoop" in {s.id for s in steps}
    got = get_adapter("m12_reservoir.ground_hoop")(
        {"gamma_w_kN_m3": 10, "Hw_m": 4.0, "R_int_m": 5.0, "sigma_s_mpa": 164.97}
    )
    assert got["T_base_kN_per_m"] == pytest.approx(200.0, rel=REL)
    assert got["As_cm2_per_m"] == pytest.approx(12.12, rel=REL)


def test_ref_08_uplift_rule():
    """U = 10 pi 5.3^2 2 = 1764.9 kN; G 1500 -> FS 0.850 FAIL, G 2000 -> FS 1.133 PASS (fs 1.1)."""
    u = ground_foundation.uplift_force(10.0, 5.3, 2.0)
    assert u == pytest.approx(1764.9, rel=REL)
    assert GT["fs_uplift"] == 1.1
    fs, ok = ground_foundation.uplift_ok(1500.0, u, GT["fs_uplift"])
    assert fs == pytest.approx(0.850, rel=REL) and not ok
    fs, ok = ground_foundation.uplift_ok(2000.0, u, GT["fs_uplift"])
    assert fs == pytest.approx(1.133, rel=REL) and ok
    assert ground_foundation.uplift_ok(100.0, 0.0, 1.1) == (math.inf, True)
    got = get_adapter("m12_reservoir.uplift")(
        {"gamma_w_kN_m3": 10, "raft_radius_m": 5.3, "submerged_depth_m": 2.0}
    )
    assert got["uplift_kN"] == pytest.approx(1764.9, rel=REL)
    assert got["rule"] is None  # both written cases give the written verdict
    assert "FAIL" in got["_notes"]["rule"] and "PASS" in got["_notes"]["rule"]


# --------------------------------------------------------------------------- #
# Semi-buried 100 m3: geometry, backfill, uplift, soil, raft
# --------------------------------------------------------------------------- #


def test_semi_buried_geometry(semi):
    g = semi.geometry
    assert isinstance(g, m2.GroundGeometry) and g.support_type == "semi_buried"
    assert (g.D_m, g.Hw_m, g.e_wall_m) == pytest.approx((6.0, 3.55, 0.20), rel=REL)
    assert g.z_floor_m == pytest.approx(-2.0)  # raft top 2 m below the ground (DEMO)
    assert g.raft_d_m == pytest.approx(6.4 + 2 * 0.5, rel=REL)  # D_ext + 2 overhang
    assert g.raft_depth_m == pytest.approx(2.3, rel=REL)
    assert g.z_top_m == pytest.approx(-2.0 + 3.85 + 0.30 + 0.15, rel=REL)  # wall, ring, flat roof
    assert {e.name for e in g.elements} == {"roof", "top_ring_beam", "wall", "raft"}
    assert g.n_cells == 1 and g.base_fixity == "fixed" and semi.structure is None


def test_semi_buried_passes_design_loop(semi):
    t = trace_of(semi)
    assert semi.converged and len(semi.iterations) == 1
    assert t.failed_checks() == []
    assert len(t.checks()) == 91


def test_backfill_hand(semi):
    """Earth at rest, groundwater 1 m below the ground, raft top 2 m below:
    p = 0.5 (18 x 1 + (20 - 10) x 1) + 10 x 1 = 24 kPa; gamma_eq = 12 kN/m3;
    x = 2^2 / (6 x 0.2) = 3.333, k = 0.0122 - 0.333 x 0.0017 = 0.011633 (shell table),
    M = 0.011633 x 12 x 8 = 1.1168 kNm/m; N = 24 x 3.2 = 76.8 kN/m, sigma = 384 kPa."""
    t = trace_of(semi)
    assert t.get("M5.WALL.EARTH.p_base").value == pytest.approx(24.0, rel=REL)
    assert t.get("M5.WALL.EARTH.coef").value == pytest.approx(0.011633, rel=REL)
    assert t.get("M5.WALL.EARTH.Mser").value == pytest.approx(1.1168, rel=REL)
    assert t.get("M5.WALL.EARTH.Mu").value == pytest.approx(1.35 * 1.1168, rel=REL)
    assert t.get("M5.WALL.EARTH.sigma_hoop").value == pytest.approx(384.0, rel=REL)
    assert t.get("M5.WALL.EARTH.check_hoop").ok


def test_uplift_hand(semi):
    """h_sub = 2.3 - 1.0 = 1.3 m; U = 10 pi 3.7^2 1.3 = 559.1 kN;
    G = roof 128.3 + ring 44.5 + wall 374.9 + waterproofing 20.2 + raft 322.6 + backfill on the
    overhang 18 pi (7.4^2 - 6.4^2) / 4 x 2 = 390.2 -> 1280.7 kN; FS = 2.291."""
    fd = semi.foundation
    assert fd.h_sub_m == pytest.approx(1.3, rel=REL)
    assert fd.uplift_kn == pytest.approx(559.1, rel=REL)
    assert fd.G_stab_kn == pytest.approx(1280.7, rel=REL)
    assert fd.uplift_fs == pytest.approx(2.291, rel=REL)
    assert trace_of(semi).get("M6.UPLIFT.check").ok


def test_soil_pressure_and_settlement_hand(semi):
    """ELS1 FULL: N = 568.0 + water 1003.7 + live 59.3 + raft 322.6 + backfill 390.2 = 2343.8 kN,
    q = N / (pi 7.4^2 / 4) = 54.50 kPa; s = pi / 4 x 54.50 x 7.4 x (1 - 0.3^2) / 20000 = 14.4 mm."""
    t = trace_of(semi)
    assert t.get("M6.SOIL.ELS1.FULL.N").value == pytest.approx(2343.8, rel=REL)
    assert t.get("M6.SOIL.ELS1.FULL.s_34").value == pytest.approx(54.50, rel=REL)
    assert semi.foundation.settlement_m == pytest.approx(0.01441, rel=REL)
    assert t.get("M6.SETTLE.s").check is None  # indication only


def test_raft_net_pressures(semi):
    """Inside the wall the water and the raft stand on the soil: p_in = s_34 - 25 x 0.3
    - 10 x 3.55; on the overhang: p_out = s_34 - (25 x 0.3 + 18 x 2.0); ring support at
    (6.4 + 6.0) / 4 = 3.1 m."""
    t = trace_of(semi)
    s34 = t.get("M6.RAFT.p_in_ser").inputs["s_34"]
    assert t.get("M6.RAFT.p_in_ser").value == pytest.approx(s34 - 7.5 - 35.5, rel=REL)
    assert t.get("M6.RAFT.p_out_ser").value == pytest.approx(s34 - 7.5 - 36.0, rel=REL)
    assert t.get("M6.RAFT.b").value == pytest.approx(3.1, rel=REL)
    assert "M6.PUNCH.check" not in t


# --------------------------------------------------------------------------- #
# Ground tank, options
# --------------------------------------------------------------------------- #


def test_ground_tank_passes_without_backfill_or_uplift(ground):
    t = trace_of(ground)
    g = ground.geometry
    assert g.support_type == "ground" and g.z_floor_m == 0.0
    assert g.raft_depth_m == pytest.approx(0.30, rel=REL)
    assert ground.converged and t.failed_checks() == []
    assert "M5.WALL.EARTH.none" in t and "M6.UPLIFT.none" in t  # groundwater 1 m < raft 0.3 m
    assert ground.foundation.uplift_fs is None
    # R6: EC8-4 A.3.2 impulsive stiffness replaces the old rigid 1e9 kN/m
    assert t.get("M3.PER.K").value == pytest.approx(t.get("M12.EC8.K_eq").value, rel=1e-9)
    assert t.get("M3.PER.K").value < GT["lateral_stiffness_kn_m"]


def test_uplift_drives_the_raft_thickness():
    """Raft top 3.3 m deep, groundwater at the ground: t_r 0.5 m -> FS = 1749.4 / 1634.3 = 1.070
    (fails), t_r 0.6 m -> h_sub 3.9 m, U = 10 pi 3.7^2 3.9 = 1677.3 kN,
    G = 568.0 + 25 x 43.01 x 0.6 + 18 x 10.84 x 3.3 = 1856.9 kN, FS = 1.107 >= 1.1."""
    r = run("semi_buried", buried_depth_m=3.3, groundwater_depth_m=0.0)
    assert r.converged and trace_of(r).failed_checks() == []
    assert r.geometry.raft_thickness_m == pytest.approx(0.6, rel=REL)
    assert r.foundation.uplift_kn == pytest.approx(1677.3, rel=REL)
    assert r.foundation.uplift_fs == pytest.approx(1.107, rel=REL)
    assert r.iterations[-2].failing == ["M6.UPLIFT.check"]


@pytest.mark.parametrize(("fixity", "factor"), [("fixed", 1.0), ("pinned", 0.5), ("sliding", 0.0)])
def test_base_fixity_scales_the_shell_tables(fixity, factor):
    """Fixed base: M = k x 10 x 3.55^3, x = 3.55^2 / (6 x 0.2) = 10.50 -> k = 0.0063 - 0.25 x 0.0007
    = 0.006125, M = 2.740 kNm/m; pinned x 0.5 (DEMO), sliding 0 (no moment, no base shear)."""
    r = run("ground", base_fixity=fixity)
    t = trace_of(r)
    assert t.get("M5.WALL.base.Mser").value == pytest.approx(2.740 * factor, rel=REL, abs=1e-9)
    if fixity == "sliding":
        assert t.get("M5.WALL.base.V0").value == 0.0
    assert t.failed_checks() == []


def test_two_cells_partition():
    """600 m3 semi-buried: 2 cells (rule >= 500 m3), partition along a diameter, one cell full:
    M = 10 x 6.5^3 / 6 = 457.7 kNm/m; thickness increased by the loop (0.25 -> 0.45 m)."""
    r = run("semi_buried", V_m3=600)
    t = trace_of(r)
    g = r.geometry
    assert g.n_cells == 2 and g.Hw_m == pytest.approx(6.5, rel=REL)
    assert t.get("M5.PART.Mser").value == pytest.approx(457.7, rel=REL)
    assert g.element("partition").dims["e"] == pytest.approx(0.45, rel=REL)
    assert g.e_wall_m == pytest.approx(0.25, rel=REL)  # outer wall not driven by the partition
    assert r.converged
    # bars are checked after the loop (they do not drive sizing): HA25 at 5.9 cm in the partition
    assert [s.id for s in t.failed_checks()] == ["M5.PART.check_bars"]


def test_buried_too_deep_is_refused():
    with pytest.raises(ValueError, match="wall top"):
        m2.run(m2.GeometryInput(V_m3=100, support_type="semi_buried", buried_depth_m=4.0))
