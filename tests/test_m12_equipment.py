"""Valve chamber and leak test (reservoir plan R2). Hand values, tolerance 1 %.

Tank: 2 cells, S = 58.5 m2, Hw 3.5 m, freeboard 0.30 m, Q_in 10 L/s, Q_out 20 L/s, fire 60 m3,
chamber floor 2.0 m deep; DEMO configs (hydraulics.yaml Vmax 1.5 m/s, fonte DN list).
"""

import math

import pytest

from hydra_etudes.config import RESERVOIR_CONFIG_NAMES, load_config
from hydra_etudes.m12_reservoir.equipment import (
    ChamberInput,
    design,
    leak_test,
    line_roles,
    register_line,
    smallest_dn,
    wetted_area_circ,
    wetted_area_rect,
)
from hydra_etudes.m12_reservoir.equipment.lines import Line
from hydra_etudes.trace import Trace

REL = 0.01
PI = math.pi
INP = ChamberInput(Q_in_m3_s=0.010, Q_out_m3_s=0.020, S_m2=58.5, Hw_m=3.5, freeboard_m=0.30,
                   n_cells=2, V_fire_m3=60.0, floor_depth_m=2.0)  # fmt: skip


@pytest.fixture(scope="module")
def chamber():
    r, steps = design(INP)
    t = Trace()
    t.add(*steps)
    return r, t


def by(r, role, cell=1):
    return next(ln for ln in r.lines if ln.role == role and ln.cell in (cell, None))


def test_inlet_dn_from_velocity(chamber):
    """DN 80: V = 4 x 0.010 / (pi 0.08^2) = 1.99 > 1.5; DN 100: 1.27 <= 1.5 -> DN 100.
    Line = valve (0.15 + 0.100) + dismantling joint 0.20 + tap 0 = 0.45 m."""
    r, t = chamber
    ln = by(r, "inlet")
    assert ln.dn_mm == 100
    assert t.get("M12.CHAMBER.INLET.C1.V").value == pytest.approx(1.273, rel=REL)
    assert ln.length_m == pytest.approx(0.45, rel=REL)
    assert t.get("M12.CHAMBER.INLET.C1.z_mouth").value == pytest.approx(3.65, rel=REL)


def test_outlet_dn_meter_and_fire_level(chamber):
    """DN 125: V = 1.63 > 1.5; DN 150: 1.13 -> DN 150. Line = valve 0.30 + meter 0.35 +
    joint 0.20 + straight (5 + 3) x 0.15 = 1.20 -> 2.05 m. Fire level 60 / 58.5 = 1.026 m."""
    r, t = chamber
    ln = by(r, "outlet")
    assert ln.dn_mm == 150
    assert ln.length_m == pytest.approx(2.05, rel=REL)
    assert t.get("M12.CHAMBER.OUTLET.C1.z_fire").value == pytest.approx(1.026, rel=REL)


def test_overflow_capacity(chamber):
    """h = 0.30 - 0.10 = 0.20 m. DN 100 orifice 0.6 x pi 0.1^2 / 4 x sqrt(2 x 9.81 x 0.2)
    = 0.00934 < 0.010; DN 125: orifice 0.01459, weir 1.84 pi 0.125 x 0.2^1.5 = 0.0646
    -> Q_cap = 0.01459 m3/s, DN 125, no valve."""
    r, t = chamber
    ln = by(r, "overflow")
    assert ln.dn_mm == 125
    assert t.get("M12.CHAMBER.OVERFLOW.C1.Q_cap").value == pytest.approx(0.01459, rel=REL)
    assert ln.fittings == []


def test_drain_time(chamber):
    """One cell S 29.25 m2, h0 0.5, Cd 0.6, DN 80: t = 2 x 29.25 x (2 - 0.7071) /
    (0.6 x 0.0050265 x 4.4294) = 5662 s <= 7200 s; DN 60 gives 10067 s > 7200."""
    r, t = chamber
    assert by(r, "drain").dn_mm == 80
    assert t.get("M12.CHAMBER.DRAIN.C1.t").value == pytest.approx(5662, rel=REL)


def test_layout_and_quantities(chamber):
    """W = 2 x 0.5 + (0.10 x 2 + 0.15 x 2 + 0.125 x 2 + 0.08 x 2 + 0.15) + 8 x 0.40 = 5.26 m;
    L = 2.05 + 2 x 0.60 = 3.25 m; Vc = 2 (3.25 + 5.26 + 0.4) 0.2 x 2.2
    + 2 (3.65)(5.66) 0.2 = 7.840 + 8.264 = 16.10 m3. Floor 2.0 m > 1.2 m: ladder."""
    r, _ = chamber
    assert len(r.lines) == 9  # 4 lines x 2 cells + 1 bypass
    assert r.W_int_m == pytest.approx(5.26, rel=REL)
    assert r.L_int_m == pytest.approx(3.25, rel=REL)
    assert r.concrete_m3 == pytest.approx(16.10, rel=REL)
    assert r.ladder and r.all_ok
    valves = {(b.dn_mm, b.count) for b in r.boq if b.label == "robinet-vanne"}
    assert valves == {(80, 2), (100, 2), (150, 3)}  # drains, inlets, outlets + bypass


def test_pumped_inlet_adds_check_valve():
    r, _ = design(INP.model_copy(update={"pumped": True, "n_cells": 1}))
    assert "check_valve" in {f.key for f in r.lines[0].fittings}
    assert r.lines[0].length_m == pytest.approx(0.45 + 0.20 + 0.15, rel=REL)


def test_too_large_flow_is_flagged():
    r, _ = design(INP.model_copy(update={"Q_in_m3_s": 5.0}))
    assert not r.all_ok


def test_smallest_dn_and_registry():
    rows = [{"dn_mm": 100, "d_int_m": 0.1}, {"dn_mm": 80, "d_int_m": 0.08}]
    assert smallest_dn(rows, lambda d: d >= 0.09) == ({"dn_mm": 100, "d_int_m": 0.1}, True)
    assert smallest_dn(rows, lambda d: d >= 1.0)[1] is False
    assert {"inlet", "outlet", "overflow", "drain", "bypass"} <= set(line_roles())

    @register_line("test_extra")
    class Extra(Line):
        per_cell = False

        def design(self, cx, cell):
            return self._pressure_line(cx, cell, 0.005, "Extra", ["isolation_valve"])

    vc = load_config("valve_chamber")
    vc["lines"] = ["inlet", "test_extra"]
    r, _ = design(INP, cfgs={"valve_chamber": vc})
    assert [ln.role for ln in r.lines] == ["inlet", "inlet", "test_extra"]


def test_leak_test_sheet():
    """2 cells 4.875 x 6, Hw 3.5: A = 2 (29.25 + 2 (10.875) 3.5) = 210.75 m2;
    Q = 0.0005 x 210.75 = 0.1054 m3/day = 105.4 L/day; dz = 0.1054 / 58.5 = 1.80 mm/day;
    over 72 h: 5.40 mm."""
    a = wetted_area_rect(10.0, 6.0, 3.5, 2, 0.25)
    assert a == pytest.approx(210.75, rel=REL)
    r, steps = leak_test(a, 58.5, 3.5)
    assert r.loss_allowed_l_day == pytest.approx(105.4, rel=REL)
    assert r.drop_allowed_mm_day == pytest.approx(1.80, rel=REL)
    assert r.drop_allowed_test_mm == pytest.approx(5.40, rel=REL)
    assert r.readable and len(r.procedure) == 5
    assert all(s.id.startswith("M12.LEAK.") for s in steps)


def test_wetted_area_circular():
    """R 3, Hw 3.55: pi 9 + 2 pi 3 x 3.55 = 28.27 + 66.92 = 95.19 m2."""
    assert wetted_area_circ(3.0, 3.55) == pytest.approx(95.19, rel=REL)


def test_config_registered():
    assert "valve_chamber" in RESERVOIR_CONFIG_NAMES
    assert load_config("valve_chamber")["fittings"]["isolation_valve"]["a_m"] == 0.15


# --------------------------------------------------------------------------- #
# Access and safety (R3)
# --------------------------------------------------------------------------- #


def _items(r):
    return {i.key: i.quantity for i in r.items}


def test_access_elevated_tank():
    """Roof 22.4 m above the ground, inner climb 4.2 m, perimeter 20.4 m, 1 cell, elevated:
    inner 4.2 + 1.1 = 5.3 m; outer 22.4 + 1.1 = 23.5 m, cage (22.4 > 3) 23.5 - 2.5 = 21.0 m,
    landings ceil(22.4 / 6) - 1 = 3; guard rail 20.4 m; lightning 2 down conductors."""
    from hydra_etudes.m12_reservoir.equipment import AccessInput, access_items

    r, steps = access_items(AccessInput(inner_height_m=4.2, roof_above_ground_m=22.4,
                                        roof_perimeter_m=20.4, elevated=True))  # fmt: skip
    q = _items(r)
    assert q["ladder_inner"] == pytest.approx(5.3, rel=REL)
    assert q["ladder_outer"] == pytest.approx(23.5, rel=REL)
    assert q["cage"] == pytest.approx(21.0, rel=REL)
    assert q["landing"] == 3
    assert q["guard_rail"] == pytest.approx(20.4, rel=REL)
    assert q["lightning"] == 2
    assert r.outer_cage and r.guard_rail
    assert all(s.id.startswith("M12.ACCESS.") for s in steps)


def test_access_semi_buried_two_cells():
    """Roof 2.3 m above the ground, 2 cells: 2 inner ladders of 3.8 + 1.1 = 4.9 m (9.8 m),
    outer 3.4 m without cage (2.3 <= 3), guard rail on 33 m, 2 hatches, 2 vents, no lightning."""
    from hydra_etudes.m12_reservoir.equipment import AccessInput, access_items

    r, _ = access_items(AccessInput(inner_height_m=3.8, roof_above_ground_m=2.3,
                                    roof_perimeter_m=33.0, n_cells=2))  # fmt: skip
    q = _items(r)
    assert q["ladder_inner"] == pytest.approx(9.8, rel=REL)
    assert q["ladder_outer"] == pytest.approx(3.4, rel=REL)
    assert "cage" not in q and "lightning" not in q
    assert q["hatch"] == 2 and q["vent"] == 2
    assert "access_safety" in RESERVOIR_CONFIG_NAMES
