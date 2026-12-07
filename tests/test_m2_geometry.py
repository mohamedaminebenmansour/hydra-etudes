"""M2 geometry — demo 100 m3 / 20 m (hand calculations, config DEMO values)."""

import copy

import pytest

from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import Trace

REL = 0.01


@pytest.fixture(scope="module")
def demo():
    return m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20))


def test_main_dimensions(demo):
    g, _ = demo
    # D = (4*100/(pi*0.6))^(1/3) = 5.965 -> 6.00 ; Fonlladosa 1.405*100^(1/3) = 6.52 -> 6.55
    assert g.D_ratio_m == pytest.approx(6.00)
    assert g.D_fonlladosa_m == pytest.approx(6.55)
    assert g.D_m == pytest.approx(6.00) and g.diameter_method == "ratio"
    # Hw = 4*100/(pi*36) = 3.537 -> 3.55 ; V = pi*36/4*3.55 = 100.37
    assert g.Hw_m == pytest.approx(3.55)
    assert g.V_useful_m3 == pytest.approx(100.37, rel=REL)
    assert g.Hp_m == pytest.approx(3.85)  # 3.55 + 0.30
    assert g.e_wall_m == pytest.approx(0.20) and g.D_ext_m == pytest.approx(6.40)
    assert g.shaft_d_ext_m == pytest.approx(3.60) and g.shaft_d_int_m == pytest.approx(3.10)
    assert g.L_shaft_m == pytest.approx(20.95)  # 20 - 0.25 + 2.0 - 0.8
    assert g.raft_d_m == pytest.approx(7.20)
    assert g.z_top_m == pytest.approx(24.30)  # 20 + 3.85 + 0.30 + 0.15


@pytest.mark.parametrize(
    "name, volume, zc",
    [
        ("roof", 5.132, 24.225),  # pi*6.6^2/4*0.15
        ("top_ring_beam", 1.781, 24.0),  # pi*(3.3^2-3^2)*0.3
        ("wall", 14.998, 21.925),  # pi*(3.2^2-3^2)*3.85
        ("bottom_ring_beam", 4.021, 19.75),  # pi*(3.4^2-3^2)*0.5
        ("bottom_slab", 7.069, 19.875),  # pi*36/4*0.25
        ("shaft", 55.12, 9.275),  # pi*(3.6^2-3.1^2)/4*20.95
        ("raft", 32.57, -1.6),  # pi*7.2^2/4*0.8
    ],
)
def test_elements(demo, name, volume, zc):
    e = demo[0].element(name)
    assert e.volume_m3 == pytest.approx(volume, rel=REL)
    assert e.z_centroid_m == pytest.approx(zc, rel=REL)


def test_wind_widths(demo):
    g, _ = demo
    assert g.width_at(10.0) == pytest.approx(3.6)  # shaft
    assert g.width_at(19.9) == pytest.approx(6.8)  # bottom ring beam governs
    assert g.width_at(21.0) == pytest.approx(6.4)  # wall
    assert g.width_at(-1.0) == pytest.approx(3.6)  # buried shaft (wind integrates z >= 0 only)
    assert g.width_at(30.0) == 0.0


def test_imposed_dimensions_ref_03():
    g, steps = m2.run(m2.GeometryInput(D_m=6.0, Hw_m=3.55))
    assert g.V_useful_m3 == pytest.approx(100.37, rel=0.002)
    assert g.D_ratio_m is None and g.diameter_method == "imposed"
    assert not any(s.id == "M2.GEO.check_V" for s in steps)


def test_fonlladosa_and_dome():
    cfg = copy.deepcopy(load_config("geometry"))
    cfg["diameter_method"] = "fonlladosa"
    cfg["roof"]["type"] = "dome"
    g, _ = m2.run(m2.GeometryInput(V_m3=100), cfg=cfg)
    assert g.D_m == pytest.approx(6.55)
    # dome: f = 0.125*6.55 = 0.819 ; R_d = (3.275^2 + 0.819^2)/(2*0.819) = 6.958
    # V = 2*pi*6.958*0.819*0.10 = 3.580 m3
    roof = g.element("roof")
    assert roof.dims["f_d"] == pytest.approx(0.819, rel=REL)
    assert roof.dims["R_d"] == pytest.approx(6.958, rel=REL)
    assert roof.volume_m3 == pytest.approx(3.580, rel=REL)


def test_wall_thickness_table():
    g, _ = m2.run(m2.GeometryInput(V_m3=500))
    assert g.e_wall_m == pytest.approx(0.25)


def test_columns_geometry_and_input_validation():
    # V7 step N1 (spec_M12 §1.1): columns are calculated (was NotImplementedError in v1);
    # hand values of the columns geometry: tests/test_m12_columns.py
    g, _ = m2.run(m2.GeometryInput(V_m3=100, support_type="columns"))
    assert isinstance(g, m2.ColumnsGeometry) and "shaft" not in [e.name for e in g.elements]
    with pytest.raises(ValueError):
        m2.GeometryInput(V_m3=100, support_type="tripod")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        m2.GeometryInput(D_m=6.0)  # Hw missing and no V


def test_steps(demo):
    t = Trace()
    t.add(*demo[1])
    assert t.modules() == ["M2"]
    assert all(s.section in ("5.1", "5.2") for s in t.steps)
    assert t.get("M2.GEO.check_V").ok


def test_from_project():
    p = ProjectInput(
        project_name="Demo",
        population=2500,
        dotation_l_per_day=120.0,
        tank_volume_m3=100.0,
        tower_height_m=20.0,
        ground_level_m=100.0,
        critical_user_level_m=105.0,
        support_type="shaft",
        soil_q_adm_kpa=100.0,
        wind_q_kpa=0.7,
        seismic_ag_g=0.15,
        soil_class="B",
    )
    inp = m2.GeometryInput.from_project(p)
    assert inp.V_m3 == 100.0 and inp.tower_height_m == 20.0


def test_element_area_and_centroid_steps(demo):
    g, steps = demo
    t = Trace()
    t.add(*steps)
    # wall: A = pi*(3.2^2 - 3^2) = 3.896 m2 ; V = 3.896 * 3.85 = 14.998 ; z = (20 + 23.85)/2
    assert t.get("M2.EL.wall.A").value == pytest.approx(3.896, rel=REL)
    assert t.get("M2.EL.wall.V").substituted == "V = 3.90 × 3.85"
    assert t.get("M2.EL.wall.z").value == pytest.approx(21.925, rel=REL)
    # shaft section pi*(3.6^2 - 3.1^2)/4 = 2.631 m2
    assert t.get("M2.EL.shaft.A").value == pytest.approx(2.631, rel=REL)
    for e in g.elements:
        assert t.get(f"M2.EL.{e.name}.A").value == e.area_m2
        assert t.get(f"M2.EL.{e.name}.z").value == e.z_centroid_m


def test_characteristics_table(demo):
    rows = demo[0].characteristics_table()
    assert [r["element"] for r in rows] == [e.name for e in demo[0].elements]
    raft = next(r for r in rows if r["element"] == "raft")
    assert raft["A_m2"] == pytest.approx(40.715, rel=REL)  # pi*7.2^2/4
    assert raft["z_centroid_m"] == pytest.approx(-1.6)


def test_hw_exact_and_rounding(demo):
    t = Trace()
    t.add(*demo[1])
    assert t.get("M2.GEO.Hw_exact").value == pytest.approx(3.537, rel=REL)  # 400/(pi*36)
    cfg = copy.deepcopy(load_config("geometry"))
    cfg["round_up_hw_m"] = 0
    g, _ = m2.run(m2.GeometryInput(V_m3=100), cfg=cfg)
    assert g.Hw_m == pytest.approx(3.537, rel=REL)
    assert g.V_useful_m3 == pytest.approx(100.0, rel=1e-9)


def test_tower_height_default_from_config():
    g, steps = m2.run(m2.GeometryInput(V_m3=100))
    assert g.tower_height_m == load_config("geometry")["default_tower_height_m"]
    assert any(s.id == "M2.GEO.H" for s in steps)


def test_dome_wind_width_from_config():
    cfg = copy.deepcopy(load_config("geometry"))
    cfg["roof"]["type"] = "dome"
    cfg["roof"]["dome_wind_width_ratio"] = 0.5
    g, _ = m2.run(m2.GeometryInput(V_m3=100), cfg=cfg)
    assert g.element("roof").wind_width_m == pytest.approx(0.5 * 6.6)  # d_roof = 6 + 2*0.3
