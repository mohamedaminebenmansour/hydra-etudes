"""Roof slab and raft of the rectangular tank, and the buried type (plan phase 3b).

Hand values, tank 4 x 4 m inside, Hw 2.5 m, 1 cell, defaults of rect_tank.yaml (e 0.25, roof 0.20,
raft 0.35, overhang 0.30, freeboard 0.30), earth cover 0.5 m, raft top 3.5 m and groundwater
2.0 m below the ground:
- roof g = 25 * 0.20 + 18 * 0.5 = 14 kPa; q = 5 kPa (covered roof);
- simply supported square plate, centre moment (Timoshenko, alpha = 0.0368 for nu = 0):
  M = alpha (1 + nu) q a^2 = 0.0368 * 1.2 * 16 = 0.707 kNm/m per kPa (FEM within 3 %);
- clamped square plate, moment at mid-edge -0.0513 q a^2 = 0.821 kNm/m per kPa;
- W_walls = 25 * 2 (4.5 + 4) 0.25 * 2.8 = 297.5 kN; W_roof = 14 * 4.5^2 = 283.5 kN;
  A_r = 5.1^2 = 26.01 m2; W_raft = 25 * 26.01 * 0.35 = 227.6 kN; W_water = 10 * 40 = 400 kN;
  q_full = (297.5 + 283.5 + 227.6 + 400) / 26.01 = 46.47 kPa;
- h_sub = 3.5 + 0.35 - 2.0 = 1.85 m; U = 10 * 26.01 * 1.85 = 481.2 kN;
  FS = (297.5 + 283.5 + 227.6) / 481.2 = 1.680 >= 1.1.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hydra_etudes.catalogue.run import run_type
from hydra_etudes.m12_reservoir.rect.slabs import design_slabs
from hydra_etudes.m12_reservoir.rect.tank import RectTankInput, design


@pytest.fixture(scope="module")
def small():
    res, _ = design(RectTankInput(L_m=4, B_m=4, Hw_m=2.5, n_cells=1, buried_depth_m=0.0))
    s, steps = design_slabs(res, 0.5, raft_depth_m=3.5, groundwater_depth_m=2.0)
    return s, {st.id: st.value for st in steps}


def test_loads_and_weights(small):
    s, v = small
    exp = {"M12.RSLAB.ROOF.g": 14.0, "M12.RSLAB.ROOF.q": 5.0, "M12.RSLAB.W_walls": 297.5,
           "M12.RSLAB.W_roof": 283.5, "M12.RSLAB.A_r": 26.01, "M12.RSLAB.W_raft": 227.6,
           "M12.RSLAB.W_water": 400.0, "M12.RSLAB.q_full": 46.47, "M12.RSLAB.U": 481.2,
           "M12.RSLAB.FS_up": 1.680}  # fmt: skip
    for sid, val in exp.items():
        assert v[sid] == pytest.approx(val, rel=0.01), sid
    assert s.all_ok


def test_plate_moments_against_timoshenko(small):
    _, v = small
    assert v["M12.RSLAB.ROOF.span_x.m1"] == pytest.approx(0.0368 * 1.2 * 16, rel=0.03)
    assert v["M12.RSLAB.RAFT.edge_x.m1"] == pytest.approx(0.0513 * 16, rel=0.03)


def test_no_cover_uses_the_roof_live_load():
    res, _ = design(RectTankInput(L_m=4, B_m=4, Hw_m=2.5, n_cells=1))
    _, steps = design_slabs(res, 0.0)
    v = {st.id: st.value for st in steps}
    assert v["M12.RSLAB.ROOF.g"] == pytest.approx(5.0) and v["M12.RSLAB.ROOF.q"] == pytest.approx(
        1.0
    )
    assert "M12.RSLAB.UPLIFT" not in v  # no groundwater given


def test_buried_type(tmp_path: Path):
    base = {"L_m": 4, "B_m": 4, "Hw_m": 2.5, "n_cells": 1, "cover_m": 0.5}
    r = run_type("rect_enterre", base, tmp_path / "a")
    v = {s.id: s.value for s in r.result.steps}
    # z_top = 0.20 + 0.5 = 0.7 m; d_r = 2.8 + 0.7 = 3.5 m; q_eq = 10 + 18 * 0.7 = 22.6 kPa
    assert v["CAT.ENT.d_r"] == pytest.approx(3.5) and v["CAT.ENT.q_eq"] == pytest.approx(22.6)
    assert r.result.failed == []
    # groundwater at 0.5 m below the ground: h_sub = 3.85 - 0.5 = 3.35 m -> FS < 1.1, said
    r = run_type("rect_enterre", {**base, "groundwater_depth_m": 0.5}, tmp_path / "b")
    assert "M12.RSLAB.UPLIFT" in r.result.failed
