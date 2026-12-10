"""Rectangular tank (reservoir plan R1): plate solvers and tank design. Hand values, 1 %.

Plate references: Timoshenko & Woinowsky-Krieger, Theory of Plates and Shells, square plate under
uniform load q, nu = 0.3: simply supported, centre M = 0.0479 q a^2; clamped, centre
M = 0.0231 q a^2, middle of an edge M = -0.0513 q a^2. Long wall fixed at the base, free
elsewhere, nu = 0: cylindrical bending, base M = -gamma H^3 / 6.
"""

import math

import pytest

from hydra_etudes.config import RESERVOIR_CONFIG_NAMES, load_config
from hydra_etudes.m12_reservoir.rect import (
    PlateProblem,
    PlateResult,
    RectTankInput,
    design,
    earth_profile,
    get_solver,
    k0_jaky,
    register,
    settlement,
    solver_names,
)
from hydra_etudes.trace import Trace

REL = 0.01


def square(edge, **kw):
    return PlateProblem(a_m=1.0, b_m=1.0, t_m=0.01, base=edge, right=edge, top=edge, left=edge,
                        pressure=((0.0, 1.0), (1.0, 1.0)), E_kpa=1e7, nu=0.3, mesh_size_m=0.0625,
                        max_divisions=16, **kw)  # fmt: skip


# --------------------------------------------------------------------------- #
# Plate solvers
# --------------------------------------------------------------------------- #


def test_pynite_simply_supported_square_matches_timoshenko():
    r = get_solver("pynite").solve(square("pinned"))
    assert r.Mx_span == pytest.approx(0.0479, rel=REL)
    assert r.My_span == pytest.approx(0.0479, rel=REL)


def test_pynite_clamped_square_matches_timoshenko():
    r = get_solver("pynite").solve(square("fixed"))
    assert r.Mx_span == pytest.approx(0.0231, rel=REL)
    assert r.My_base == pytest.approx(-0.0513, rel=REL)
    assert r.Mx_edge == pytest.approx(-0.0513, rel=REL)


def test_pynite_long_cantilever_wall_matches_beam():
    """gamma 10, H 3: M = -10 x 27 / 6 = -45 kNm/m at mid-length of the base."""
    pb = PlateProblem(a_m=12.0, b_m=3.0, t_m=0.25, base="fixed", right="free", top="free",
                      left="free", pressure=((0.0, 30.0), (3.0, 0.0)), nu=0.0, mesh_size_m=0.25,
                      min_divisions=12, max_divisions=48)  # fmt: skip
    r = get_solver("pynite").solve(pb)
    mid = min((f for f in r.field if f[1] == 0.0), key=lambda f: abs(f[0] - 6.0))
    assert mid[3] == pytest.approx(-45.0, rel=REL)
    assert r.side_reaction_max == 0.0  # free sides: no reaction


def test_pressure_profile_interpolates_and_is_zero_outside():
    pb = PlateProblem(a_m=1, b_m=4, t_m=0.2, pressure=((0.0, 30.0), (3.0, 0.0)))
    assert pb.p_at(1.5) == pytest.approx(15.0)
    assert pb.p_at(3.5) == 0.0
    assert pb.p_base == 30.0


TABLE = {
    "base:fixed/right:fixed/top:pinned/left:fixed": [
        {"b_over_a": 0.5, "Mx_span": 0.010, "Mx_edge": -0.020, "My_span": 0.015, "My_base": -0.040,
         "side": 0.20},
        {"b_over_a": 1.0, "Mx_span": 0.020, "Mx_edge": -0.040, "My_span": 0.010, "My_base": -0.030,
         "side": 0.30},
    ]
}  # fmt: skip


def test_table_solver_interpolates_and_refuses_outside():
    s = get_solver("table", {"plate_tables": TABLE})
    pb = PlateProblem(a_m=4.0, b_m=3.0, t_m=0.25, top="pinned",
                      pressure=((0.0, 30.0), (3.0, 0.0)))  # fmt: skip
    r = s.solve(pb)  # b/a = 0.75 -> halfway: My_base coef -0.035, x 30 x 9 = -9.45
    assert r.My_base == pytest.approx(-9.45, rel=REL)
    assert r.Mx_span == pytest.approx(0.015 * 270, rel=REL)
    assert r.side_reaction_max == pytest.approx(0.25 * 30 * 3, rel=REL)
    with pytest.raises(ValueError, match="outside"):
        s.solve(pb.model_copy(update={"a_m": 1.0}))
    with pytest.raises(ValueError, match="No plate table"):
        s.solve(pb.model_copy(update={"top": "free"}))


def test_solver_registry_is_open_for_new_strategies():
    assert {"pynite", "table"} <= set(solver_names())
    with pytest.raises(ValueError, match="Unknown plate solver"):
        get_solver("nope")

    @register("constant_test")
    class Constant:
        name = "constant_test"

        def __init__(self, cfg):
            pass

        def solve(self, problem):
            return PlateResult(solver=self.name, Mx_span=1, Mx_edge=-1, My_span=1, My_base=-1,
                               side_reaction_max=0)  # fmt: skip

    assert get_solver("constant_test").solve(square("fixed")).My_base == -1


# --------------------------------------------------------------------------- #
# Soil and settlement
# --------------------------------------------------------------------------- #


def test_k0_jaky():
    assert k0_jaky(30.0) == pytest.approx(0.5, rel=REL)
    assert k0_jaky(35.0) == pytest.approx(1 - math.sin(math.radians(35)), rel=1e-9)


def test_earth_profile_with_groundwater():
    """K0 0.5, gamma 18 / 20, buried 2 m, groundwater 1 m above the raft:
    p0 = 0.5 (18 x 1 + 10 x 1) + 10 x 1 = 24 kPa; at the groundwater level 0.5 x 18 x 1 = 9."""
    pts = earth_profile(0.5, 18.0, 20.0, 10.0, 2.0, 1.0)
    assert pts == ((0.0, pytest.approx(24.0)), (1.0, pytest.approx(9.0)), (2.0, 0.0))
    assert earth_profile(0.5, 18.0, 20.0, 10.0, 0.0, 0.0) == ()


def test_settlement_rigid_plate():
    """pi/4 x 50 x 10 x (1 - 0.09) / 20000 = 0.01787 m."""
    assert settlement(math.pi / 4, 50.0, 10.0, 0.3, 20000.0) == pytest.approx(0.01787, rel=REL)


def test_config_registered():
    assert "rect_tank" in RESERVOIR_CONFIG_NAMES
    assert load_config("rect_tank")["meta"]["status"] == "DEMO"


# --------------------------------------------------------------------------- #
# Tank design with the table solver: every number by hand
# --------------------------------------------------------------------------- #


def table_cfgs():
    rc = load_config("rect_tank")
    rc["solver"] = "table"
    rc["plate_tables"] = {"base:fixed/right:fixed/top:pinned/left:fixed": [
        {"b_over_a": 0.1, "Mx_span": 0.010, "Mx_edge": -0.020, "My_span": 0.015,
         "My_base": -0.040, "side": 0.20},
        {"b_over_a": 2.0, "Mx_span": 0.010, "Mx_edge": -0.020, "My_span": 0.015,
         "My_base": -0.040, "side": 0.20}]}  # fmt: skip
    return {"rect_tank": rc}


def test_tank_with_table_solver_hand_values():
    """L 8, B 5, Hw 3, freeboard 0.30 -> H 3.30, 1 cell, buried 0 (no earth).
    p_W = 30 kPa; constant coefs: M_base = -0.040 x 30 x 3.3^2 = -13.068 kNm/m (inner face, V);
    Mu = 1.35 x 13.068 = 17.64; side reaction 0.20 x 30 x 3.3 = 19.8 kN/m -> As_N = 19.8 /
    (2 sigma_s) added to the horizontal steel."""
    r, steps = design(RectTankInput(L_m=8, B_m=5, Hw_m=3, buried_depth_m=0.0), cfgs=table_cfgs())
    t = Trace()
    t.add(*steps)
    assert r.H_m == pytest.approx(3.30, rel=REL)
    assert r.volume_m3 == pytest.approx(120.0, rel=REL)
    assert t.get("M12.RECT.LONG.V_in.Mser").value == pytest.approx(13.068, rel=REL)
    assert t.get("M12.RECT.LONG.V_in.Mu").value == pytest.approx(17.64, rel=REL)
    assert t.get("M12.RECT.LONG.V_out.Mser").value == pytest.approx(0.015 * 30 * 3.3**2, rel=REL)
    sig = t.get("M12.RECT.LONG.H_in.As_N").inputs["sigma_s"]
    as_m = t.get("M12.RECT.LONG.H_in.As_N").inputs["As_M"]
    assert t.get("M12.RECT.LONG.H_in.As_N").inputs["N"] == pytest.approx(19.8, rel=REL)
    assert t.get("M12.RECT.LONG.H_in.As_N").value == pytest.approx(as_m + 19.8 / (2 * sig), rel=REL)
    assert {p.panel for p in r.panels} == {"LONG", "SHORT"}  # 1 cell: no partition
    assert "M12.RECT.p_earth" not in {s.id for s in steps}


# --------------------------------------------------------------------------- #
# Tank design with PyNite (2 cells, buried, groundwater)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def two_cells():
    return design(RectTankInput(L_m=10, B_m=6, Hw_m=3.5, n_cells=2, groundwater_depth_m=1.0))


def test_two_cells_geometry_and_weights_by_hand(two_cells):
    """V = (10 - 0.25) x 6 x 3.5 = 204.75 m3. Vc = 2 (10.5 + 6) 0.25 x 3.8 + 6 x 0.25 x 3.8
    + 11.1 x 7.1 x 0.35 + 10.5 x 6.5 x 0.20 = 31.35 + 5.70 + 27.58 + 13.65 = 78.28 m3."""
    r, _ = two_cells
    assert r.volume_m3 == pytest.approx(204.75, rel=REL)
    assert r.H_m == pytest.approx(3.80, rel=REL)
    assert r.concrete_m3 == pytest.approx(78.28, rel=REL)
    q = (25 * 78.2835 + 10 * 204.75) / (11.1 * 7.1)
    b_eq = math.sqrt(4 * 11.1 * 7.1 / math.pi)
    assert r.settlement_m == pytest.approx(math.pi / 4 * q * b_eq * 0.91 / 20000, rel=REL)
    assert r.settlement_ok


def test_two_cells_earth_with_groundwater_by_hand(two_cells):
    """Buried 1.5 m, groundwater 1.0 m below the ground -> 0.5 m above the raft;
    p = 0.5 (18 x 1.0 + 10 x 0.5) + 10 x 0.5 = 16.5 kPa; surcharge 0.5 x 10 = 5 kPa."""
    _, steps = two_cells
    t = Trace()
    t.add(*steps)
    assert t.get("M12.RECT.h_gw").value == pytest.approx(0.5, rel=REL)
    assert t.get("M12.RECT.p_earth").value == pytest.approx(16.5, rel=REL)
    assert t.get("M12.RECT.p_Q").value == pytest.approx(5.0, rel=REL)


def test_partition_held_on_three_edges_is_lighter_than_cantilever(two_cells):
    """Review method point: gamma Hw^3 / 6 = 10 x 3.5^3 / 6 = 71.46 kNm/m for the free
    cantilever; the plate held by the outer walls carries much less."""
    r, _ = two_cells
    part = next(p for p in r.panels if p.panel == "PART").results["W"]
    assert abs(part.My_base) < 10 * 3.5**3 / 6 * 0.6
    assert r.all_ok


def test_two_cells_trace_is_complete(two_cells):
    r, steps = two_cells
    ids = [s.id for s in steps]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("M12.RECT.") for i in ids)
    assert {e.step for e in r.elements} <= {i.rsplit(".", 1)[0] for i in ids}
    assert len(r.elements) == 3 * 4  # 3 panel kinds x 2 directions x 2 faces
    assert r.steel_kg == pytest.approx(sum(e.steel_kg for e in r.elements), rel=1e-9)
