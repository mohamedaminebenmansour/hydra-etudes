"""M13 R4: elevations (spec_M13 §3): priority survey > user > DEM > missing, local AAIGrid read by
hand (bilinear, 1 %), points outside the grid reported, DEM profiles for M10 (count, spacing,
cover), DEM vs typed check, OpenTopography through the M11 code with a mocked request (no network)
and a fake key that never leaks."""

import logging
import sys
import time

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import profile as m10_profile
from hydra_etudes.m11_etude_aep import elevation as m11_dem
from hydra_etudes.m13_reseau import elevation as el
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import pains, topology

REL = 0.01
CFG = load_config("network_design")
COVER = CFG["design"]["cover_m"]
DS = CFG["dem"]["sample_step_m"]

# 3 x 3 cells of 10 m, lower-left corner (0, 0): centres x 5, 15, 25; y 25 (row 0), 15, 5
SMALL = """ncols 3
nrows 3
xllcorner 0
yllcorner 0
cellsize 10
NODATA_value -9999
100 110 120
130 140 150
160 170 -9999
"""


def _plane_grid(nc: int, nr: int, cell: float, x0: float = 0.0, y0: float = 0.0) -> str:
    """Plane z = 100 + 0.1 (x - x0) + 0.2 (y - y0) on the cell centres (bilinear read exact)."""
    rows = []
    for r in range(nr):
        y = cell * (nr - 1 - r + 0.5)
        rows.append(" ".join(f"{100 + 0.1 * cell * (c + 0.5) + 0.2 * y:.6f}" for c in range(nc)))
    head = f"ncols {nc}\nnrows {nr}\nxllcorner {x0}\nyllcorner {y0}\ncellsize {cell}\n"
    return head + "\n".join(rows) + "\n"


@pytest.fixture
def small(tmp_path):
    path = tmp_path / "mnt.asc"
    path.write_text(SMALL, encoding="ascii")
    return el.load_local_dem(path)


def _local(nodes):
    """Local plane project; nodes: [(key, x, y, props)]."""
    p = m.new_project("essai", local=True)
    ids = {}
    for key, x, y, props in nodes:
        p, ids[key], _ = m.add_node(p, "junction", xy=(x, y), props=props)
    return p, ids


def test_local_grid_bilinear_by_hand(small):
    """(12.5, 18): column (12.5 - 5) / 10 = 0.75, row (25 - 18) / 10 = 0.7: north 100 + 7.5 =
    107.5, south 130 + 7.5 = 137.5, z = 107.5 + 0.7 x 30 = 128.5. (10, 20): t = u = 0.5 -> 120.
    (40, 10) outside the cell centres; (22, 8) next to the no-data cell -> no value."""
    assert small.crs == "project"  # 10 m cells: metres of the project
    p, ids = _local([("A", 10.0, 20.0, {}), ("B", 12.5, 18.0, {}), ("C", 40.0, 10.0, {}),
                     ("D", 22.0, 8.0, {})])  # fmt: skip
    res = el.assign_elevations(p, dem_grid=small)
    z = {k: res.project.nodes[v].props.get("elevation_m") for k, v in ids.items()}
    assert z["A"].value == pytest.approx(120.0, rel=REL) and z["A"].source == "dem"
    assert z["B"].value == pytest.approx(128.5, rel=REL)
    assert z["C"] is None and z["D"] is None  # never silently given a value
    names = [res.project.nodes[ids[k]].name for k in ("C", "D")]
    assert res.outside == names
    (out,) = [f for f in res.findings if f.code == "outside_dem"]
    assert out.severity == "warning" and all(n in out.message for n in names)
    assert out.objects == [ids["C"], ids["D"]] and not out.step.check.ok
    s = next(x for x in res.steps if x.id == f"M13.DEM.{ids['B']}.z")
    assert s.formula == m11_dem.BILINEAR_FORMULA  # the M11 read, not a copy
    assert s.inputs["t"] == pytest.approx(0.75) and s.inputs["u"] == pytest.approx(0.7)
    hist = [c for c in res.project.history if c.field == "elevation_m"]
    assert [(c.target, c.source) for c in hist] == [(ids["A"], "dem"), (ids["B"], "dem")]


def test_priority_survey_user_dem(small):
    """Node A (10, 20): DEM 120. Survey > user > DEM; a value is never replaced by a lower source,
    an equal source replaces."""
    p, ids = _local([("A", 10.0, 20.0, {}), ("B", 12.5, 18.0, {}), ("C", 8.0, 22.0, {})])
    a, b, c = ids["A"], ids["B"], ids["C"]
    res = el.assign_elevations(p, dem_grid=small, survey={a: 121.0}, user={a: 119.0, b: 127.0})
    q = res.project
    za, zb, zc = (q.nodes[k].props["elevation_m"] for k in (a, b, c))
    assert (za.value, za.source) == (121.0, "survey")
    assert (zb.value, zb.source) == (127.0, "user")
    assert zc.source == "dem" and zc.value == pytest.approx(112.0, rel=REL)  # 103 + 0.3 x 30
    # later: a user value does not replace the survey; the DEM does not replace the user value
    r2 = el.assign_elevations(q, dem_grid=small, user={a: 50.0})
    assert r2.project.nodes[a].props["elevation_m"].source == "survey"
    assert r2.project.nodes[a].props["elevation_m"].value == 121.0
    assert r2.project.nodes[b].props["elevation_m"].value == 127.0
    assert len(r2.project.history) == len(q.history)  # nothing changed, nothing logged
    # a user value replaces a DEM value (higher), a new survey replaces a survey (equal)
    r3 = el.assign_elevations(q, user={c: 113.0}, survey={a: 121.5})
    assert r3.project.nodes[c].props["elevation_m"].source == "user"
    assert r3.project.nodes[a].props["elevation_m"].value == 121.5
    last = [(h.target, h.old, h.new, h.source) for h in r3.project.history[-2:]]
    assert last == [(a, 121.0, 121.5, "survey"), (c, pytest.approx(112.0), 113.0, "user")]
    with pytest.raises(ValueError, match="absent"):
        el.assign_elevations(q, user={"node-99": 1.0})


def test_dem_vs_typed_check(small):
    """C (8, 22): DEM 112.0, typed 125 -> |dz| 13 > 10 m warning; E (14, 16): DEM 109 + 0.9 x 30
    = 136, survey 140 -> 4 m, check passes, no finding."""
    warn = CFG["dem"]["diff_warn_m"]
    p, ids = _local([("C", 8.0, 22.0, {"elevation_m": 125.0}), ("E", 14.0, 16.0, {})])
    res = el.assign_elevations(p, dem_grid=small, survey={ids["E"]: 140.0})
    (f,) = [x for x in res.findings if x.code == "dem_mismatch"]
    assert f.objects == [ids["C"]] and f.severity == "warning"
    assert f.step.check.lhs == pytest.approx(13.0, rel=REL) and f.step.check.rhs == warn
    assert "125.00" in f.message and "112.00" in f.message
    ok = next(s for s in res.steps if s.id == f"M13.DEM.{ids['E']}.dz")
    assert ok.check.ok and ok.check.lhs == pytest.approx(4.0, rel=REL)
    assert res.project.nodes[ids["C"]].props["elevation_m"].value == 125.0  # user kept


def test_vertex_elevations_and_topology_jump(small):
    """Vertex (10, 15): t 0.5, u 0 on the row 130 / 140 -> 135 (source dem). Elevation jump now
    also between consecutive vertices: ends 100 and 101, vertex 135 -> two jumps > 30 m."""
    p, ids = _local([("A", 5.0, 25.0, {"elevation_m": 100.0}),
                     ("B", 25.0, 5.0, {"elevation_m": 101.0})])  # fmt: skip
    p, pid, _ = m.add_pipe(p, ids["A"], ids["B"], vertices_xy=[(10.0, 15.0)], de_mm=110,
                           pn_bar=10, material="PE100")  # fmt: skip
    assert not [f for f in topology.check(p) if f.code == "elevation_jump"]  # ends: 1 m
    res = el.assign_elevations(p, dem_grid=small)
    v = res.project.pipes[pid].vertices[1]
    assert v.z.value == pytest.approx(135.0, rel=REL) and v.z.source == "dem"
    assert res.project.history[-1].field == "vertices[1].z"
    prof = topology.profile(res.project, res.project.pipes[pid])
    assert [round(z, 3) for _, z in prof] == [100.0, 135.0, 101.0]
    assert prof[1][0] == pytest.approx(11.180, rel=REL)  # sqrt(5^2 + 10^2)
    jumps = [f for f in topology.check(res.project) if f.code == "elevation_jump"]
    assert len(jumps) == 2 and jumps[0].step.check.lhs == pytest.approx(35.0, rel=REL)
    # user value on the vertex wins over the DEM; an end vertex is a node, refused
    r2 = el.assign_elevations(res.project, user={(pid, 1): 102.0}, dem_grid=small)
    assert r2.project.pipes[pid].vertices[1].z.value == 102.0
    assert not [f for f in topology.check(r2.project) if f.code == "elevation_jump"]
    with pytest.raises(ValueError, match="sommet 0"):
        el.assign_elevations(res.project, user={(pid, 0): 1.0})
    # the vertex elevation survives the JSON file
    assert m.from_json(m.to_json(r2.project)) == r2.project


def test_survey_from_m10_profile():
    """Pipe 0 -> 100 m along x, vertex at 40 m; survey PK 0 / 50 / 100 with TN 10 / 20 / 40:
    ends 10 and 40, vertex 10 + 10 x 40 / 50 = 18 (source survey)."""
    p, ids = _local([("A", 0.0, 0.0, {}), ("B", 100.0, 0.0, {})])
    p, pid, _ = m.add_pipe(p, ids["A"], ids["B"], vertices_xy=[(40.0, 0.0)], de_mm=110,
                           pn_bar=10, material="PE100")  # fmt: skip
    pts = tuple(m10_profile.ProfilePoint(point=i + 1, pk_m=pk, tn_m=tn, projet_m=tn - 1.0,
                                         depth_m=1.0)
                for i, (pk, tn) in enumerate([(0, 10.0), (50, 20.0), (100, 40.0)]))  # fmt: skip
    prof = m10_profile.Profile(points=pts, level_reference="axis")
    values, steps = el.survey_from_profile(p, pid, prof)
    assert values[ids["A"]] == 10.0 and values[ids["B"]] == 40.0
    assert values[(pid, 1)] == pytest.approx(18.0, rel=REL) and steps[0].value == values[(pid, 1)]
    res = el.assign_elevations(p, survey=values, survey_note="levé PL-xx")
    assert res.project.pipes[pid].vertices[1].z.source == "survey"
    rev, _ = el.survey_from_profile(p, pid, prof, reverse=True)
    assert rev[ids["A"]] == 40.0 and rev[(pid, 1)] == pytest.approx(24.0, rel=REL)  # 40 - 20 x 0.8


def test_pipe_profile_sampling_cover_and_m10(tmp_path):
    """Plane z = 100 + 0.1 x + 0.2 y, cells of 10 m. Pipe A (5, 30) -> B (55, 30): L = 50 m,
    samples every 10 m -> 6 points, TN = 106 + 0.1 (5 + s); pipe A -> C (5, 77): L = 47 m ->
    0, 10 ... 40, 47 (6 points, last spacing 7 m). Pipe line = TN - cover."""
    path = tmp_path / "plan.asc"
    path.write_text(_plane_grid(8, 9, 10.0), encoding="ascii")
    g = el.load_local_dem(path)
    p, ids = _local([("A", 5.0, 30.0, {}), ("B", 55.0, 30.0, {}), ("C", 5.0, 77.0, {})])
    p, p1, _ = m.add_pipe(p, ids["A"], ids["B"], de_mm=110, pn_bar=10, material="PE100")
    p, p2, _ = m.add_pipe(p, ids["A"], ids["C"], de_mm=110, pn_bar=10, material="PE100")
    out = {pp.pipe_id: pp for pp in el.pipe_profiles(p, g)}
    pr1, pr2 = out[p1].profile, out[p2].profile
    assert [q.pk_m for q in pr1.points] == pytest.approx([0, 10, 20, 30, 40, 50])
    tn1 = [106.5 + 0.1 * s for s in (0, 10, 20, 30, 40, 50)]
    assert [q.tn_m for q in pr1.points] == pytest.approx(tn1, rel=1e-6)
    assert all(q.projet_m == pytest.approx(q.tn_m - COVER) and q.depth_m == COVER
               for q in pr1.points)  # fmt: skip
    assert [q.pk_m for q in pr2.points] == pytest.approx([0, 10, 20, 30, 40, 47])
    assert pr2.points[-1].tn_m == pytest.approx(100 + 0.5 + 0.2 * 77, rel=REL)
    assert pr1.points[0].note == CFG["dem"]["profile_label"] == out[p1].label
    assert "à remplacer par le levé" in out[p1].label
    n_step = next(s for s in out[p2].steps if s.id == f"M13.DEM.{p2}.n")
    assert n_step.value == 6 and n_step.inputs == {"L": pytest.approx(47.0), "ds": DS}
    # M10 reads it back (CSV of run_profile) and finds the depth consistent
    csv_path = tmp_path / "P_mnt.csv"
    csv_path.write_text(el.profile_csv(pr2), encoding="utf-8")
    back = m10_profile.load_profile(csv_path)
    assert [q.pk_m for q in back.points] == pytest.approx([0, 10, 20, 30, 40, 47])
    geom, _ = m10_profile.run(back)
    assert geom.depth_consistency_ok and geom.n_points == 6
    # step of the config: 5 m -> 11 points on 50 m; outside the grid -> no profile, counted
    cfg5 = {**CFG, "dem": {**CFG["dem"], "sample_step_m": 5.0}}
    (pp5,) = el.pipe_profiles(p, g, pipe_ids=[p1], cfg=cfg5)
    assert len(pp5.profile.points) == 11
    p, far, _ = m.add_node(p, "junction", xy=(200.0, 30.0))
    p, p3, _ = m.add_pipe(p, ids["B"], far, de_mm=110, pn_bar=10, material="PE100")
    (pp3,) = el.pipe_profiles(p, g, pipe_ids=[p3])
    assert pp3.profile is None and pp3.outside > 0


def test_sample_chainages():
    assert el.sample_chainages(50.0, 10.0) == pytest.approx([0, 10, 20, 30, 40, 50])
    assert el.sample_chainages(47.0, 10.0) == pytest.approx([0, 10, 20, 30, 40, 47])
    assert el.sample_chainages(50.0004, 10.0)[-1] == pytest.approx(50.0004)  # end, not 2 points
    assert len(el.sample_chainages(50.0004, 10.0)) == 6
    with pytest.raises(ValueError):
        el.sample_chainages(10.0, 0.0)


def test_grid_crs_and_file_formats(tmp_path, monkeypatch):
    deg = "ncols 2\nnrows 2\nxllcorner 10.0\nyllcorner 36.7\ncellsize 0.01\n1 2\n3 4\n"
    assert el.read_grid(deg).crs == "wgs84"
    assert el.read_grid(SMALL).crs == "project"
    assert el.read_grid(deg, crs="project").crs == "project"
    tif = tmp_path / "mnt.tif"
    tif.write_bytes(b"II*\x00")
    monkeypatch.setitem(sys.modules, "tifffile", None)  # not installed -> French message
    with pytest.raises(ValueError, match="tifffile.*AAIGrid"):
        el.load_local_dem(tif)
    bad = tmp_path / "x.asc"
    bad.write_text("ncols 2\n", encoding="ascii")
    with pytest.raises(ValueError, match="Grille x.asc"):
        el.load_local_dem(bad)
    (tmp_path / "notes.md").write_text("-", encoding="utf-8")
    assert [f.name for f in el.local_dem_files(tmp_path)] == ["mnt.tif", "x.asc"]


def test_local_grid_cached(tmp_path):
    path = tmp_path / "mnt.asc"
    path.write_text(SMALL, encoding="ascii")
    g1 = el.load_local_dem(path)
    assert el.load_local_dem(path) is g1  # parsed once
    p, ids = _local([("A", 10.0, 20.0, {})])
    el.assign_elevations(p, dem_grid=g1)
    assert (20.0, 10.0) in g1.memo  # read memo per grid


# ---- OpenTopography through the M11 code: mocked request, fake key ----

KEY = "FaKe+Key/R4=="  # invented; + / = to test the URL-encoded forms too
ECFG = load_config("etude_aep")["studio"]["map"]["elevation"]


def _geo_project():
    p = m.new_project("geo")
    p, a, _ = m.add_node(p, "junction", lonlat=(10.1000, 36.8000))
    p, b, _ = m.add_node(p, "junction", lonlat=(10.1050, 36.8020))
    return p, a, b


def _deg_grid() -> str:
    """30 x 30 cells of 0.01 deg from (10.0, 36.7): z = 100 + column."""
    rows = [" ".join(str(100 + c) for c in range(30)) for _ in range(30)]
    return "ncols 30\nnrows 30\nxllcorner 10.0\nyllcorner 36.7\ncellsize 0.01\n" + \
        "\n".join(rows) + "\n"  # fmt: skip


def _leaks(key: str, *texts: str) -> bool:
    from urllib.parse import quote, quote_plus

    forms = {key, quote(key, safe=""), quote_plus(key)}
    return any(f in t for f in forms for t in texts)


def test_opentopography_mocked_key_never_leaks(tmp_path, monkeypatch, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    p, a, b = _geo_project()
    calls = []

    def fake_fetch(url, timeout_s, user_agent):
        calls.append(url)
        return _deg_grid().encode("ascii")

    monkeypatch.setattr(m11_dem, "fetch_dem", fake_fetch)
    monkeypatch.delenv(ECFG["env_var"], raising=False)
    g, msg = el.opentopography_dem(p, allow_fetch=True, cache_dir=tmp_path)
    assert g is None and "désactivée" in msg and not calls  # no key: nothing asked
    monkeypatch.setenv(ECFG["env_var"], KEY)
    g, msg = el.opentopography_dem(p, allow_fetch=False, cache_dir=tmp_path)
    assert g is None and "cache" in msg and not calls  # only when the user asks
    g, msg = el.opentopography_dem(p, allow_fetch=True, cache_dir=tmp_path)
    assert msg == "" and g.crs == "wgs84" and len(calls) == 1 and _leaks(KEY, calls[0])
    res = el.assign_elevations(p, dem_grid=g)
    za = res.project.nodes[a].props["elevation_m"]
    # lon 10.1: column (10.1 - 10.005) / 0.01 = 9.5 -> 100 + 9.5 = 109.5
    assert za.value == pytest.approx(109.5, rel=REL) and za.source == "dem"
    g2, _ = el.opentopography_dem(p, allow_fetch=True, cache_dir=tmp_path)
    assert g2 is not None and len(calls) == 1  # second time from the cache
    # a failing request: the message and the log never hold the key
    monkeypatch.setattr(m11_dem, "fetch_dem", lambda url, *a: (_ for _ in ()).throw(
        RuntimeError(f"échec {url}")))  # fmt: skip
    for f in tmp_path.iterdir():
        f.unlink()
    g3, msg3 = el.opentopography_dem(p, allow_fetch=True, cache_dir=tmp_path)
    assert g3 is None and msg3
    out = capsys.readouterr()
    files = " ".join(f.name + f.read_text(encoding="ascii") for f in tmp_path.iterdir())
    texts = (out.out, out.err, caplog.text, msg, msg3, repr(g), m.to_json(res.project),
             " ".join(s.model_dump_json() for s in res.steps), files)  # fmt: skip
    assert not _leaks(KEY, *texts)


def test_ref09_dem_elevation_extraction():
    assert pains.dem_elevation_extraction() is None


@pytest.mark.timing
def test_500_pipes_dem_sampling_fast():
    """500 pipes (50 m main, 30 m branches) on a grid that covers them: elevations of 501 nodes
    and profiles every 10 m well under 1 s each; the second read of the grid is memoised."""
    net = pains.network_500()
    text = _plane_grid(520, 16, 10.0, 499990.0, 399990.0)
    g = el.read_grid(text, crs="project")
    t = time.perf_counter()
    res = el.assign_elevations(net, dem_grid=g)
    t_nodes = time.perf_counter() - t
    t = time.perf_counter()
    profs = el.pipe_profiles(net, g)
    t_prof = time.perf_counter() - t
    assert not res.outside and all(pp.profile is not None for pp in profs)
    assert len(profs) == 500
    assert t_nodes < 2.0 and t_prof < 5.0, (t_nodes, t_prof)
