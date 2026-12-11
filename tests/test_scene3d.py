"""3D scene of every reservoir type, built from the trace only (plan phase 6, docs/spec_scene3d.md).

Expected sizes are the designed dimensions read in the default runs of the catalogue (hand values
of the M2 / M12 / CAT.BC steps, see the comments); tolerance 1 %.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hydra_etudes.catalogue.run import run_type
from hydra_etudes.m12_reservoir.scene.model import Part
from hydra_etudes.scene3d import build_scene, value_text, write_scene
from hydra_etudes.scene3d.geometry import dome_base_radius, extent
from hydra_etudes.scene3d.index import StepIndex
from hydra_etudes.trace import CalcStep

REL = 0.01


def _run(tmp: Path, key: str):
    r = run_type(key, {}, tmp / key, title=key)
    scene = build_scene(r.result.steps, title=key, kind=key)
    assert scene is not None
    ids = {s.id for s in r.result.steps}
    return r, scene, ids


def _bounds(scene, pid):
    return extent(scene.part(pid))


def _common(scene, ids):
    """Every size names steps that are in the trace; every concrete part has a source."""
    assert scene.missing_sources(ids) == []
    for p in scene.parts:
        if p.group in ("structure", "water", "rebar", "equipment"):
            assert p.sources, p.id
    for c in scene.callouts:
        assert scene.part(c.part) and c.lines
    assert set(scene.steps) <= ids


@pytest.fixture(scope="module")
def chateau(tmp_path_factory):
    return _run(tmp_path_factory.mktemp("ch"), "chateau_fut")


def test_chateau_fut_sizes_equal_the_design(chateau):
    _, scene, ids = chateau
    _common(scene, ids)
    lo, hi = scene.bounds
    # M2: raft z_b = -2.0, roof top z = 24.3 (H 20 + slab 0.25 ... + roof 0.15), raft D 9.45
    assert lo[2] == pytest.approx(-2.0, rel=REL)
    assert hi[2] == pytest.approx(24.3, rel=REL)
    raft = scene.part("raft")
    assert raft.radius == pytest.approx(9.45 / 2, rel=REL)
    wall = scene.part("wall")  # D 6.0, e 0.20: inner r 3.0, outer 3.2, z 20.0 -> 23.85
    assert (wall.inner_radius, wall.radius) == (pytest.approx(3.0), pytest.approx(3.2))
    assert (wall.start[2], wall.end[2]) == (pytest.approx(20.0), pytest.approx(23.85))
    shaft = scene.part("shaft")  # Ds 3.6, t 0.25
    assert shaft.radius - shaft.inner_radius == pytest.approx(0.25, rel=REL)
    water = scene.part("water")  # D 6.0, Hw 3.55 on the bottom slab top (z 20.0)
    assert water.end[2] - water.start[2] == pytest.approx(3.55, rel=REL)
    assert water.radius == pytest.approx(3.0, rel=REL)


def test_chateau_rebar_and_callouts(chateau):
    _, scene, _ = chateau
    hoops = [p for p in scene.parts if p.id.startswith("wall_hoops_B")]
    assert len(hoops) == 4  # bands B1..B4 of M3.HOOP
    b1 = scene.part("wall_hoops_B1")  # 9 HA10 per metre: spacing 1/9 m, B1 from depth 3.55 to 2.55
    assert b1.spacing == pytest.approx(1 / 9, rel=REL) and b1.diameter == pytest.approx(0.010)
    assert b1.end[2] - b1.start[2] == pytest.approx(1.0, rel=REL)
    wall = next(c for c in scene.callouts if c.part == "wall")
    assert "cerces (bas) : HA10 e = 11.1 cm (2 nappes)" in wall.lines
    labels = [g.label for g in scene.gauges]
    assert labels == ["Volume", "Hauteur d'eau", "Pression sur le sol", "Marge minimale"]
    assert scene.gauges[0].step == "M2.GEO.V"


def test_ground_and_semi_buried(tmp_path):
    for key in ("sol_circulaire", "semi_enterre"):
        _, scene, ids = _run(tmp_path, key)
        _common(scene, ids)
        assert "shaft" not in {p.id for p in scene.parts}
        assert scene.part("raft").radius == pytest.approx(7.4 / 2, rel=REL)  # D_ext 6.4 + 2 x 0.5
        if key == "semi_enterre":  # raft top at -1.5 m (buried 1.5 m), groundwater at -1.0 m
            assert scene.part("raft").end[2] == pytest.approx(-1.5, rel=REL)
            assert scene.part("groundwater").end[2] == pytest.approx(-1.0, rel=REL)
            assert scene.part("terrain").inner_radius == pytest.approx(3.2, rel=REL)


def test_brise_charge(tmp_path):
    _, scene, ids = _run(tmp_path, "brise_charge")
    _common(scene, ids)
    w = scene.part("water")  # a = 1.20, Hw = 1.00
    assert w.size == (pytest.approx(1.2), pytest.approx(1.2), pytest.approx(1.0))
    assert scene.part("inlet").radius == pytest.approx(0.04)  # D 0.08
    assert scene.part("overflow").end[2] == pytest.approx(1.0)  # crest at the max level
    assert scene.part("roof").min[2] == pytest.approx(1.3)  # H = Hw + f = 1.3


def _step(sid, value, inputs, unit="m", check=None):
    return CalcStep(
        id=sid,
        title=sid,
        formula="-",
        inputs=inputs,
        value=value,
        unit=unit,
        reference="test",
        check=check,
    )


def rect_trace(buried: bool = False) -> list[CalcStep]:
    """Hand trace of a 2-cell tank: L 10.0, B 6.0, e 0.25, e_p 0.25, H 3.8, Hw 3.5."""
    g = {
        "Lx": 10.5,
        "Ly": 6.5,
        "B": 6.0,
        "e": 0.25,
        "H": 3.8,
        "n": 2,
        "e_p": 0.25,
        "ov": 0.3,
        "t_r": 0.35,
        "t_c": 0.2,
    }
    steps = [
        _step("M12.RECT.Vc", 78.28, g, "m3"),
        _step("M12.RECT.V", 204.75, {"L": 10.0, "n": 2, "e_p": 0.25, "B": 6.0, "Hw": 3.5}, "m3"),
        _step("M12.RECT.a_long", 4.875, {"L": 10.0, "n": 2, "e_p": 0.25}),
        _step("M12.RSLAB.W_raft", 689.6, {"gamma_c": 25.0, "A_r": 78.81, "t_r": 0.35}, "kN"),
        _step("M12.RSLAB.A_r", 78.81, {"Lx": 10.5, "Ly": 6.5, "ov": 0.3}, "m2"),
        _step("M12.RECT.LONG.V_in.As_prov", 7.07e-4, {"n": 9, "phi": 0.01}, "m2/m"),
        _step("M12.RECT.LONG.V_in.d", 0.21, {"h": 0.25, "c": 0.04}),
    ]
    if buried:
        steps.append(_step("CAT.ENT.z_top", 0.7, {"t_c": 0.2, "h_c": 0.5}))
    return steps


def test_rect_from_hand_trace():
    steps = rect_trace()
    scene = build_scene(steps, title="cuve", kind="rect")
    assert scene is not None and scene.kind == "rect"
    _common(scene, {s.id for s in steps})
    lo, hi = _bounds(scene, "wall_long_s")
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == (10.5, 0.25, 3.8)
    p = scene.part("partition_1")  # after cell 1: x = 0.25 + 4.875
    assert p.min[0] == pytest.approx(5.125) and p.size[0] == pytest.approx(0.25)
    w2 = scene.part("water_2")
    assert w2.min[0] == pytest.approx(5.375) and w2.size == (4.875, 6.0, 3.5)
    raft = scene.part("raft")
    assert raft.min == (-0.3, -0.3, -0.35) and raft.size[0] == pytest.approx(11.1)
    bars = scene.part("wall_long_s_V_in")  # inner face y = e - c = 0.21, HA10 every 1/9 m
    assert bars.origin[1] == pytest.approx(0.21) and bars.spacing == pytest.approx(1 / 9)
    assert len(bars.bar_starts()) == 10 * 9 + 1  # inner length Lx - 2e = 10.0 m
    assert scene.part("roof").min[2] == 3.8


def test_rect_buried_has_cover_and_backfill():
    scene = build_scene(rect_trace(buried=True), title="cuve", kind="rect")
    cover = scene.part("cover")  # 0.5 m of soil on the 0.2 m roof
    assert cover.min[2] == pytest.approx(4.0) and cover.size[2] == pytest.approx(0.5)
    assert {p.id for p in scene.parts} >= {"backfill_n", "backfill_s", "backfill_e", "backfill_w"}
    assert "terrain" not in {p.id for p in scene.parts}
    # soil is translucent so the whole buried tank stays visible
    assert cover.material == "backfill" and scene.part("backfill_n").material == "backfill"


def test_no_tank_no_scene():
    assert build_scene([_step("M10.X", 1.0, {})], title="conduite") is None


def test_value_texts():
    ix = StepIndex(
        [
            _step("T.A", 0.000502, {"n": 10, "phi": 0.008}, "m2"),
            _step("T.B", 0.0011, {"layers": 2, "n": 7, "phi": 0.01}, "m2/m"),
        ]
    )
    assert value_text(ix, {"label": "x", "step": "T.A", "kind": "bars"}).text == "10 HA8"
    assert value_text(ix, {"label": "x", "step": "T.B", "kind": "bars"}).text == (
        "HA10 e = 14.3 cm (2 nappes)"
    )
    assert value_text(ix, {"label": "x", "step": "missing"}) is None


def test_dome_extent():
    # cap R = 5.0, rise f = 1.0: base radius sqrt(25 - 16) = 3.0
    p = Part(
        id="roof",
        label="r",
        group="structure",
        shape="dome",
        start=(0, 0, 10.0),
        radius=5.0,
        height=1.0,
        width=0.1,
    )
    assert dome_base_radius(p) == pytest.approx(3.0)
    lo, hi = extent(p)
    assert lo == (pytest.approx(-3.0), pytest.approx(-3.0), 10.0) and hi[2] == pytest.approx(11.1)


def test_scene_rebuilt_from_saved_trace_and_glb(tmp_path, chateau):
    r, scene, _ = chateau
    saved = [json.loads(s.model_dump_json()) for s in r.result.steps]
    again = build_scene(saved, title="chateau_fut", kind="chateau_fut")
    assert again.model_dump() == scene.model_dump()
    files = write_scene(scene, tmp_path)
    data = files["glb"].read_bytes()
    magic, version, total = struct.unpack("<III", data[:12])
    assert (magic, version, total) == (0x46546C67, 2, len(data))
    n = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20 : 20 + n])
    assert len(gltf["nodes"]) == len(scene.parts)
    assert {nd["extras"]["id"] for nd in gltf["nodes"]} == {p.id for p in scene.parts}
    js = json.loads(files["scene"].read_text(encoding="utf-8"))
    assert js["cartouche"] == [] and js["steps"]["M2.GEO.V"]["unit"] == "m3"


def test_project_run_writes_scene_and_api(tmp_path):
    from hydra_etudes.api import create_app
    from hydra_etudes.projet import workflow as wf
    from hydra_etudes.projet.ouvrages import run_ouvrage
    from hydra_etudes.projet.repository import ProjectRepository

    repo = ProjectRepository(tmp_path / "projects")
    p = repo.create("Adduction douar")
    p, oid = wf.add_reservoir(p, "brise_charge", "BC 1")
    p = wf.set_value(p, f"{oid}.H_up_m", 200.0)
    p, oid2 = wf.add_reservoir(p, "sol_circulaire", "R 100")
    repo.save(p)
    s = run_ouvrage(repo, p.id, oid)
    assert s.scene == "scene.json"
    assert {f.name for f in s.files} >= {"scene.json", "scene.glb"}
    run = json.loads((repo.outputs(p.id) / oid / "run.json").read_text(encoding="utf-8"))
    assert run["scene"] == "scene.json"
    c = TestClient(
        create_app(out_root=tmp_path / "out", projects_root=tmp_path / "projects"),
        base_url="http://127.0.0.1",
    )
    r = c.get(f"/api/projets/{p.id}/ouvrages/{oid}/scene")
    assert r.status_code == 200
    sc = r.json()
    assert dict(sc["cartouche"])["Ouvrage"] == "BC 1"
    assert any(i["origin"] for i in sc["inputs"])
    assert c.get(f"/api/projets/{p.id}/ouvrages/{oid2}/scene").status_code == 404
    assert "viewer3d" in c.get("/api/workflow").json()


@pytest.mark.slow
@pytest.mark.parametrize("key", ["chateau_poteaux", "rect_sol", "rect_enterre", "bache_reprise"])
def test_slow_types(tmp_path, key):
    _, scene, ids = _run(tmp_path, key)
    _common(scene, ids)
    if key == "chateau_poteaux":  # 6 columns D 0.5 on r 3.2, footings B 3.0, z -2.0 -> 19.3
        cols = [p for p in scene.parts if p.id.startswith("column_")]
        assert len(cols) == 6 and all(c.radius == pytest.approx(0.25) for c in cols)
        assert scene.part("footing_1").size[0] == pytest.approx(3.0)
        assert scene.bounds[0][2] == pytest.approx(-2.0) and scene.bounds[1][2] == pytest.approx(
            19.3
        )
    if key == "bache_reprise":  # Lx 14.2, suction D 0.15 at c 0.075, dead water 0.5 m
        assert scene.part("suction").start[2] == pytest.approx(0.075)
        assert scene.part("dead_water").size[2] == pytest.approx(0.5)
        assert scene.part("wall_long_s").size[0] == pytest.approx(14.2)
