"""IFC4 export of a tank scene (reservoir plan R7): the IFC repeats the scene, nothing else.

Hand scene: a 10 x 0.25 x 3.8 m wall, a DN 100 pipe 3.45 m long, 4 bars HA12 at 0.30 m over
1.0 m, a guard rail of 3 points, a water volume (skipped). Checked: classes from the config,
schema validation, world bounding boxes equal the scene sizes (m), property set = sources.
"""

import pytest

pytest.importorskip("ifcopenshell")
import ifcopenshell  # noqa: E402
import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import numpy as np  # noqa: E402

from hydra_etudes.config import load_config  # noqa: E402
from hydra_etudes.m12_reservoir.scene import Part, Scene, ifc_export, rect_study  # noqa: E402

CFG = load_config("ifc_export")
TOL = 1e-3  # m

HAND = Scene(
    title="hand",
    kind="rect",
    bounds=((0, 0, 0), (10, 4, 5)),
    parts=[
        Part(id="wall_s", label="Voile", group="structure", shape="box", min=(-0.25, -0.25, 0.0),
             size=(10.5, 0.25, 3.8), sources=["M12.RECT.H"], checks=["M12.RECT.LONG."]),
        Part(id="pipe_inlet1", label="Arrivée DN 100", group="equipment", shape="cylinder",
             start=(2.92, -3.2, 0.6), end=(2.92, 0.25, 0.6), radius=0.05, material="pipe",
             sources=["M12.CHAMBER.INLET.C1.DN"]),
        Part(id="bars_s_in_V", label="HA12", group="rebar", shape="bars", origin=(0.0, -0.04, 0.0),
             along=(0.0, 0.0, 3.8), across=(1.0, 0.0, 0.0), spacing=0.30, diameter=0.012,
             material="steel", sources=["M12.RECT.LONG.V_in.As_prov"]),
        Part(id="guard_rail", label="Garde-corps", group="access", shape="polyline",
             points=[(0, 0, 5), (10, 0, 5), (10, 4, 5)], radius=0.025, material="steel_light",
             sources=["M12.ACCESS.L_rail"]),
        Part(id="water_c1", label="Eau", group="water", shape="box", min=(0, 0, 0),
             size=(1, 1, 1), material="water", sources=["M12.RECT.H"]),
    ],
)  # fmt: skip


@pytest.fixture(scope="module")
def hand():
    return ifc_export.build(HAND, CFG)


def by_tag(m, tag):
    return next(e for e in m.by_type("IfcElement") if e.Tag == tag)


def bbox(e):
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    v = np.array(ifcopenshell.geom.create_shape(s, e).geometry.verts).reshape(-1, 3)
    return v.min(0), v.max(0)


def test_class_rules():
    rules = CFG["classes"]
    assert ifc_export.ifc_class("fit_inlet1_isolation_valve", rules) == ("IfcValve", "ISOLATING")
    assert ifc_export.ifc_class("fit_x_check_valve", rules) == ("IfcValve", "CHECK")
    assert ifc_export.ifc_class("fit_outlet1_flow_meter", rules)[0] == "IfcFlowMeter"
    assert ifc_export.ifc_class("fit_inlet1_dismantling_joint", rules)[0] == "IfcPipeFitting"
    assert ifc_export.ifc_class("hatch_1", rules) == ("IfcDoor", "TRAPDOOR")
    assert ifc_export.ifc_class("something_new", rules)[0] == "IfcBuildingElementProxy"


def test_bar_starts_by_hand():
    starts = HAND.part("bars_s_in_V").bar_starts()  # floor(1.0 / 0.3) + 1 = 4
    assert [round(s[0], 6) for s in starts] == [0.0, 0.3, 0.6, 0.9]


def test_hand_scene_is_valid_ifc4_in_metres(hand):
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(hand, log)
    assert log.statements == []
    assert hand.schema == "IFC4"
    kinds = sorted(e.is_a() for e in hand.by_type("IfcElement"))
    assert kinds == ["IfcPipeSegment", "IfcRailing", "IfcReinforcingBar", "IfcWall"]  # no water


def test_geometry_equals_the_scene(hand):
    lo, hi = bbox(by_tag(hand, "wall_s"))
    assert lo == pytest.approx([-0.25, -0.25, 0.0], abs=TOL)
    assert hi == pytest.approx([10.25, 0.0, 3.8], abs=TOL)
    lo, hi = bbox(by_tag(hand, "pipe_inlet1"))  # axis along y, radius 0.05
    assert lo == pytest.approx([2.87, -3.2, 0.55], abs=TOL)
    assert hi == pytest.approx([2.97, 0.25, 0.65], abs=TOL)
    bars = by_tag(hand, "bars_s_in_V")
    assert len(bars.Representation.Representations[0].Items) == 4
    assert bars.NominalDiameter == pytest.approx(0.012) and bars.BarLength == pytest.approx(3.8)
    lo, hi = bbox(bars)
    assert lo == pytest.approx([-0.006, -0.046, 0.0], abs=TOL)
    assert hi == pytest.approx([0.906, -0.034, 3.8], abs=TOL)
    rail = by_tag(hand, "guard_rail")
    assert len(rail.Representation.Representations[0].Items) == 2


def test_properties_carry_the_sources(hand):
    wall = by_tag(hand, "wall_s")
    ps = ue.get_psets(wall)[CFG["pset"]]
    assert ps["Sources"] == "M12.RECT.H" and ps["Checks"] == "M12.RECT.LONG."
    assert "PROTOTYPE" in ps["Status"]
    assert ue.get_material(wall).Name == CFG["materials"]["concrete"]
    assert ue.get_container(wall).is_a("IfcBuildingStorey")


def test_demo_scene_exports_every_part():
    scene = Scene(**rect_study.demo_contract()["scene"])
    m = ifc_export.build(scene, CFG)
    kept = [p for p in scene.parts if p.group not in CFG["skip_groups"]]
    els = m.by_type("IfcElement")
    assert sorted(e.Tag for e in els) == sorted(p.id for p in kept)
    rebar = [p for p in kept if p.group == "rebar"]
    assert len(m.by_type("IfcReinforcingBar")) == len(rebar) == 28
    for e in els:  # every element has a solid the kernel can build
        bbox(e)
