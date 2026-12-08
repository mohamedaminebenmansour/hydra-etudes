"""M13 R1: data model of a network drawn on the map (spec_M13 §1). Hand values, tolerance 1 %."""

import json

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import geo
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.trace import Trace

# Two points of a square in Nord Tunisie (EPSG 22391), metres
A_XY = (500000.0, 400000.0)
B_XY = (500300.0, 400400.0)


def _two_nodes(epsg=None):
    p = m.new_project("essai", epsg)
    p, a, _ = m.add_node(p, "reservoir", xy=A_XY, props={"elevation_m": 250.0, "head_m": 254.0})
    p, b, _ = m.add_node(p, "junction", xy=B_XY, props={"elevation_m": 220.0})
    return p, a, b


def test_config_is_demo_and_default_crs():
    cfg = load_config("network_design")
    assert cfg["meta"]["status"] == "DEMO"
    p = m.new_project("x")
    assert p.crs_epsg == cfg["crs"]["default_epsg"] == 22391
    assert p.units == "SI"
    assert p.rules == cfg["design"]
    with pytest.raises(ValueError, match="non accepté"):
        m.new_project("x", 4326)


def test_stable_ids_and_automatic_names():
    p, a, b = _two_nodes()
    assert (a, b) == ("node-1", "node-2")
    assert [n.name for n in p.nodes.values()] == ["N1", "N2"]
    assert all(n.name_auto for n in p.nodes.values())
    p, pid, _ = m.add_pipe(p, a, b)
    assert pid == "pipe-1" and p.pipes[pid].name == "P1"
    # an imported id is kept as it is
    p, nid, _ = m.add_node(p, "drain", xy=(500100.0, 400100.0), id="J-10", name="J-10",
                           source="import", by="import")  # fmt: skip
    assert nid == "J-10" and p.nodes[nid].name_auto is False
    with pytest.raises(ValueError, match="déjà utilisé"):
        m.add_node(p, "junction", xy=A_XY, id="J-10")


def test_every_node_type_accepted_with_its_properties():
    p = m.new_project("types")
    props = {
        "junction": {"demand_m3_s": 0.002},
        "reservoir": {"head_m": 300.0},
        "tank": {"min_level_m": 0.5, "max_level_m": 4.0, "init_level_m": 3.0, "diameter_m": 8.0},
        "source": {"static_level_m": 180.0, "dynamic_level_m": 170.0, "yield_m3_s": 0.01},
        "standpipe": {"demand_m3_s": 0.0005},
        "connection": {"demand_m3_s": 0.0001},
        "bc": {"overflow_level_m": 210.0, "volume_m3": 10.0},
        "valve": {"valve_type": "PRV", "diameter_m": 0.1, "pressure_setting_kpa": 300.0},
        "pump": {"power_w": 15000.0, "head_curve": [(0.0, 60.0), (0.01, 50.0), (0.02, 30.0)]},
        "air_valve": {"diameter_m": 0.05},
        "drain": {"diameter_m": 0.08},
    }
    assert set(props) == set(m.NODE_PROPS)
    for i, (kind, pr) in enumerate(props.items()):
        p, nid, _ = m.add_node(p, kind, xy=(500000.0 + 10 * i, 400000.0),
                               props={"elevation_m": 200.0, **pr})  # fmt: skip
        assert p.nodes[nid].kind == kind
    assert p.nodes["node-4"].props["yield_m3_s"].unit == "m3/s"
    with pytest.raises(ValueError, match="inconnue"):
        m.add_node(p, "junction", xy=A_XY, props={"head_m": 3.0})
    with pytest.raises(ValueError, match="Type de vanne"):
        m.add_node(p, "valve", xy=A_XY, props={"valve_type": "XYZ"})


def test_projected_length_hand_value_and_step():
    p, a, b = _two_nodes()
    # straight: sqrt(300^2 + 400^2) = 500 m
    p1, pid, steps = m.add_pipe(p, a, b)
    pipe = p1.pipes[pid]
    assert pipe.length_geom_m.value == pytest.approx(500.0, rel=0.01)
    assert pipe.length_m == pytest.approx(500.0, rel=0.01)
    assert pipe.length_geom_m.source == "calc"
    step = next(s for s in steps if s.id == "M13.PIPE.pipe-1.L_geom")
    assert step.value == pytest.approx(500.0, rel=0.01) and step.unit == "m"
    # through the corner (500300, 400000): 300 + 400 = 700 m
    p2, pid2, _ = m.add_pipe(p, a, b, vertices_xy=[(500300.0, 400000.0)])
    assert p2.pipes[pid2].length_geom_m.value == pytest.approx(700.0, rel=0.01)
    assert len(p2.pipes[pid2].vertices) == 3


@pytest.mark.parametrize("epsg, lon", [(22391, 9.9), (22332, 9.0)])
def test_length_from_wgs84_along_central_meridian(epsg, lon):
    # 0.01 deg of latitude at 36 deg N, Clarke 1880 (IGN): M = a (1 - e2) / (1 - e2 sin^2)^1.5
    # = 6 334 855 / 0.996477 = 6 357 252 m/rad -> 1109.54 m; x k0 (0.999626 Lambert Nord Tunisie,
    # 0.9996 UTM) -> 1109.1 m
    p = m.new_project("geo", epsg)
    p, a, _ = m.add_node(p, "junction", lonlat=(lon, 36.0))
    p, b, _ = m.add_node(p, "junction", lonlat=(lon, 36.01))
    p, pid, _ = m.add_pipe(p, a, b)
    assert p.pipes[pid].length_geom_m.value == pytest.approx(1109.1, rel=0.01)
    pt = p.nodes[a].point
    assert (pt.lon, pt.lat) == (lon, 36.0)


def test_wgs84_projected_round_trip_within_1_mm():
    pts = [(9.9, 36.0), (10.1, 35.6), (9.5, 36.8)]
    for epsg in (22391, 22332):
        back = geo.to_wgs84(geo.from_wgs84(pts, epsg), epsg)
        for (lo, la), (lo2, la2) in zip(pts, back, strict=True):
            assert abs(lo - lo2) < 1e-8 and abs(la - la2) < 1e-8  # 1e-8 deg ~ 1 mm


def test_internal_diameter_from_catalogue():
    p, a, b = _two_nodes()
    # DEMO defaults: PE100 DE 110 PN 10 -> SDR17, e = 6.6 mm -> Di = 110 - 2 x 6.6 = 96.8 mm
    p1, pid, steps = m.add_pipe(p, a, b)
    pipe = p1.pipes[pid]
    assert pipe.di_m.value == pytest.approx(0.0968, rel=0.01)
    assert pipe.di_m.source == "calc" and "M10.PIPE.DE110_SDR17.Di" in pipe.di_m.note
    assert pipe.de_mm.source == "demo" and pipe.pn_bar.source == "demo"
    assert pipe.roughness_m.value == pytest.approx(1.0e-5) and pipe.hw_c.value == 150
    assert "M10.PIPE.DE110_SDR17.Di" in [s.id for s in steps]
    # DE 90 PN 16 -> SDR11, e = 8.2 mm -> Di = 73.6 mm (given = source user)
    p2, pid2, steps2 = m.add_pipe(p, a, b, de_mm=90, pn_bar=16)
    assert p2.pipes[pid2].di_m.value == pytest.approx(0.0736, rel=0.01)
    assert p2.pipes[pid2].de_mm.source == "user"
    # change of section: Di follows the catalogue, the history keeps old and new
    p3, _, _ = m.set_pipe_section(p1, pid, de_mm=160, pn_bar=16, at="t1")
    assert p3.pipes[pid].di_m.value == pytest.approx((160 - 2 * 14.6) / 1000, rel=0.01)
    di_changes = m.history_of(p3, pid, "di_m")
    assert [(c.old, c.new) for c in di_changes if c.action == "set"][-1] == pytest.approx(
        (0.0968, 0.1308), rel=0.01
    )
    with pytest.raises(ValueError, match="set_pipe_section"):
        m.set_value(p1, pid, "de_mm", 200)
    # one Trace can hold the steps of several pipes of the same section
    tr = Trace()
    tr.add(*m.unique_steps([*steps, *steps2, *m.add_pipe(p1, a, b)[2]]))
    assert "M13.PIPE.pipe-2.L_geom" in tr


def test_imported_pipe_outside_catalogue_keeps_its_values():
    p, a, b = _two_nodes()
    p, pid, steps = m.add_pipe(
        p,
        a,
        b,
        material="FONTE",
        de_mm=100,
        pn_bar=25,
        di_m=0.1,
        roughness_m=1e-4,
        hw_c=130,
        source="import",
        by="import",
    )
    pipe = p.pipes[pid]
    assert (pipe.di_m.value, pipe.di_m.source, pipe.hw_c.value) == (0.1, "import", 130)
    assert [s.id for s in steps] == ["M13.PIPE.pipe-1.L_geom"]
    with pytest.raises(ValueError, match="absent de config/pipes.yaml"):
        m.add_pipe(p, a, b, material="FONTE", de_mm=100, pn_bar=25, di_m=0.1)


def test_study_length_overrides_and_is_flagged():
    p, a, b = _two_nodes()
    p, pid, _ = m.add_pipe(p, a, b)
    assert not p.pipes[pid].length_is_study
    p2 = m.set_value(
        p, pid, "length_study_m", 512.0, source="survey", by="topographe", at="2026-12-08"
    )
    pipe = p2.pipes[pid]
    assert pipe.length_is_study and pipe.length_m == pytest.approx(512.0, rel=0.01)
    assert pipe.length_geom_m.value == pytest.approx(500.0, rel=0.01)  # kept
    assert pipe.length_study_m.source == "survey"
    last = p2.history[-1]
    assert (last.target, last.field, last.old, last.new, last.by, last.at) == (
        pid,
        "length_study_m",
        None,
        512.0,
        "topographe",
        "2026-12-08",
    )
    p3 = m.set_value(p2, pid, "length_study_m", None)
    assert not p3.pipes[pid].length_is_study and p3.pipes[pid].length_m == pytest.approx(500.0)
    with pytest.raises(ValueError, match="non modifiable"):
        m.set_value(p, pid, "length_geom_m", 1.0)
    # the input project is not changed (pure functions)
    assert not p.pipes[pid].length_is_study


def test_sources_and_append_only_history():
    p, a, b = _two_nodes()
    n0 = len(p.history)
    p2 = m.set_value(p, b, "elevation_m", 221.37, source="dem", by="mnt", at="t2")
    p3 = m.set_value(p2, b, "elevation_m", 221.5, source="survey", by="topographe", at="t3")
    assert p3.nodes[b].props["elevation_m"].source == "survey"
    assert p3.history[: len(p2.history)] == p2.history  # append-only
    changes = [c for c in m.history_of(p3, b, "elevation_m") if c.action == "set"]
    assert [(c.old, c.new, c.source) for c in changes] == [
        (None, 220.0, "user"), (220.0, 221.37, "dem"), (221.37, 221.5, "survey"),
    ]  # fmt: skip
    assert [c.seq for c in p3.history] == list(range(1, len(p3.history) + 1))
    assert len(p3.history) == n0 + 2
    # deterministic: same calls, same project
    assert m.to_json(_two_nodes()[0]) == m.to_json(p)


def test_zone_with_population():
    p = m.new_project("zones")
    sq = [(500000.0, 400000.0), (501000.0, 400000.0), (501000.0, 401000.0), (500000.0, 401000.0)]
    p, zid, _ = m.add_zone(p, polygon_xy=sq, population=1200, name_prefix="A", source="demo")
    z = p.zones[zid]
    assert (zid, z.name, z.population.value, z.population.source) == ("zone-1", "Z1", 1200, "demo")
    p = m.set_value(p, zid, "demand_m3_s", 0.0025, source="user")
    assert p.zones[zid].demand_m3_s.unit == "m3/s"


def test_json_round_trip_exact(tmp_path):
    p, a, b = _two_nodes()
    p, c, _ = m.add_node(
        p,
        "pump",
        lonlat=(9.95, 36.02),
        props={"power_w": 7500.0, "head_curve": [(0.0, 40.0), (0.01, 30.0)]},
    )
    p, d, _ = m.add_node(p, "valve", xy=(500050.0, 400070.0),
                         props={"valve_type": "check", "diameter_m": 0.1})  # fmt: skip
    p, pid, _ = m.add_pipe(p, a, b, vertices_lonlat=[(9.92, 36.01)], de_mm=125, pn_bar=16)
    p = m.set_value(p, pid, "length_study_m", 2100.0, source="survey", by="topographe", at="t")
    p, _, _ = m.add_zone(p, polygon_xy=[(0, 0), (10, 0), (10, 10)], population=50, id="Z-X")
    path = m.save(p, tmp_path / "projet.json")
    q = m.load(path)
    assert q == p  # ids, geometry, properties, sources, history
    assert q.pipes[pid].length_is_study
    assert q.nodes[c].props["head_curve"].value == [(0.0, 40.0), (0.01, 30.0)]
    assert isinstance(q.zones["Z-X"].population.value, int)
    for n in p.nodes.values():
        x, y = geo.from_wgs84([(n.point.lon, n.point.lat)], p.crs_epsg)[0]
        assert abs(x - q.nodes[n.id].point.x) < 0.01 and abs(y - q.nodes[n.id].point.y) < 0.01
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format"] == "hydra-m13-reseau" and data["crs_epsg"] == 22391
    assert m.to_json(q) == m.to_json(p)


def test_local_project_without_crs():
    p = m.new_project("inp", local=True)
    p, a, _ = m.add_node(p, "junction", xy=(0.0, 0.0))
    p, b, _ = m.add_node(p, "junction", xy=(30.0, 40.0))
    p, pid, _ = m.add_pipe(p, a, b)
    assert p.crs_epsg is None and p.nodes[a].point.lon is None
    assert p.pipes[pid].length_geom_m.value == pytest.approx(50.0, rel=0.01)
    with pytest.raises(ValueError, match="sans système"):
        m.add_node(p, "junction", lonlat=(9.9, 36.0))


def test_load_rejects_broken_links(tmp_path):
    p, a, b = _two_nodes()
    p, pid, _ = m.add_pipe(p, a, b)
    data = json.loads(m.to_json(p))
    del data["nodes"][b]
    with pytest.raises(ValueError, match="absent du projet"):
        m.from_json(json.dumps(data))
