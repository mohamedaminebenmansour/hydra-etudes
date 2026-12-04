"""M10 import of DXF plans (Covadis): synthetic drawings on an invented route, hand values, then the
private PL-07 profile if it is there (read at run time, written in a temporary folder only).
"""

import json
import math
import re
from pathlib import Path

import ezdxf
import pytest
from pyproj import CRS, Geod, network
from pyproj.transformer import TransformerGroup

from hydra_etudes import api
from hydra_etudes.__main__ import main
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import batch, geo, scenarios
from hydra_etudes.m10_reseau import dxf_import as dx
from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m10_reseau.profile import load_profile, parse_profile
from hydra_etudes.m10_reseau.studio import NetworkData

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "demo" / "DEMO_profil_synthetique.csv"
PL07 = ROOT / "data" / "real" / "zaghdoud_pl07_profile.csv"
CFG = load_config("network_dxf")
NORD = (500_000.0, 300_000.0)  # false origin of EPSG:22391: 36 N, 9.9 E on the Carthage datum
UTM = (560_000.0, 3_960_000.0)
# number, PK, TN, projet (invented); route of 3-4-5 triangles: 50 m each, then 100 m
ROWS = [(1, 0.0, 100.0, 99.0), (2, 50.0, 101.0, 99.9), (3, 100.0, 102.0, 100.7),
        (4, 200.0, 101.5, 100.4), (5, 250.0, 100.0, 98.8)]  # fmt: skip
PLACES = [(0, 0), (30, 40), (70, 70), (150, 130), (180, 170)]


def place(origin, i):
    return origin[0] + PLACES[i][0], origin[1] + PLACES[i][1]


def drawing(units=6):
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = units
    return doc, doc.modelspace()


def polyline(msp, xyz, layer):
    msp.add_polyline3d(xyz, dxfattribs={"layer": layer})


def levels(origin, column):
    return [(*place(origin, i), r[column]) for i, r in enumerate(ROWS)]


def point_block(doc, name="TCPOINT", tags=("NUMERO", "Z_TN", "Z_PROJET", "PROF")):
    block = doc.blocks.new(name)
    for i, tag in enumerate(tags):
        block.add_attdef(tag, (0, i))
    return name


def save(doc, tmp_path, name="plan.dxf"):
    path = tmp_path / name
    doc.saveas(path)
    return path


def values(text):
    return [(p.point, p.pk_m, p.tn_m, p.projet_m) for p in parse_profile(text).points]


def one(path, **options):
    results, refused = dx.import_dxf(path, **options)
    assert len(results) == 1
    return results[0], refused


def refusal(path, **options):
    with pytest.raises(dx.DxfError) as e:
        dx.import_dxf(path, **options)
    return "\n".join(e.value.errors)


# Round trip ---------------------------------------------------------------------------------------


def route(pks, origin):
    """Bent route with the plan distances of the PKs: a new direction at each point."""
    (x, y), out = origin, []
    for i, pk in enumerate(pks):
        if i:
            a = 0.6 * math.sin(0.35 * i)
            x, y = x + (pk - pks[i - 1]) * math.cos(a), y + (pk - pks[i - 1]) * math.sin(a)
        out.append((x, y))
    return out


def draw_profile(profile, origin, how):
    doc, msp = drawing()
    xy = route([p.pk_m for p in profile.points], origin)
    if how == "polylines":
        polyline(msp, [(*q, p.tn_m) for q, p in zip(xy, profile.points, strict=True)], "TN")
        polyline(msp, [(*q, p.projet_m) for q, p in zip(xy, profile.points, strict=True)], "PROJET")
    else:
        name = point_block(doc)
        msp.add_lwpolyline(xy, dxfattribs={"layer": "CONDUITE"})
        for q, p in zip(xy, profile.points, strict=True):
            ref = msp.add_blockref(name, q, dxfattribs={"layer": "TOPO"})
            ref.add_auto_attribs({"NUMERO": str(p.point), "Z_TN": f"{p.tn_m:.2f}",
                                  "Z_PROJET": f"{p.projet_m:.2f}", "PROF": f"{p.depth_m:.2f}"})
    return doc, xy


def check_round_trip(csv, tmp_path, how):
    before = load_profile(csv)
    doc, xy = draw_profile(before, UTM if how == "blocks" else NORD, how)
    epsg = 22332 if how == "blocks" else 22391
    r, refused = one(save(doc, tmp_path), epsg=epsg)
    after = parse_profile(r.csv_text)
    assert not refused and len(after.points) == len(before.points)
    for a, b in zip(after.points, before.points, strict=True):
        assert a.pk_m - after.points[0].pk_m == pytest.approx(b.pk_m - before.points[0].pk_m,
                                                              abs=0.0051)  # fmt: skip
        assert (a.tn_m, a.projet_m) == (b.tn_m, b.projet_m)
        if how == "blocks":
            assert (a.point, a.depth_m) == (b.point, b.depth_m)
    c = r.meta["coordinates"]
    for (_, x, y, *_), q in zip(c["points"], xy, strict=True):
        assert (x, y) == pytest.approx(q, abs=0.001)
    return r, c


@pytest.mark.parametrize("how", ["polylines", "blocks"])
def test_round_trip(tmp_path, how):
    r, c = check_round_trip(DEMO, tmp_path, how)
    assert r.meta["length_m"] == load_profile(DEMO).points[-1].pk_m
    # on the ellipsoid of WGS 84 the map has the length of the plan: scale factor of the projection
    lonlat = [(p[3], p[4]) for p in c["points"]]
    length = Geod(ellps="WGS84").line_length(*zip(*lonlat, strict=True))
    assert length == pytest.approx(r.meta["length_m"], rel=0.001)


@pytest.mark.skipif(not PL07.is_file(), reason="private data absent")
@pytest.mark.parametrize("how", ["polylines", "blocks"])
def test_round_trip_of_the_private_profile(tmp_path, how):
    check_round_trip(PL07, tmp_path, how)


# Coordinate systems -------------------------------------------------------------------------------


def test_epsg_codes():
    """What the config says of the codes, read again in the registry of pyproj."""
    assert not network.is_network_enabled()
    names = {22391: "Carthage / Nord Tunisie", 22392: "Carthage / Sud Tunisie",
             22332: "Carthage / UTM zone 32N", 32632: "WGS 84 / UTM zone 32N"}  # fmt: skip
    assert set(CFG["epsg"]["systems"]) == set(names)
    for code, name in names.items():
        crs = CRS.from_epsg(code)
        assert crs.name == name and crs.prime_meridian.name == "Greenwich"
        assert [(a.direction, a.unit_name) for a in crs.axis_info] == [
            ("east", "metre"), ("north", "metre")]  # fmt: skip
        assert geo.accuracy_m(code) == (0.0 if code == 32632 else 14.0)
    # PROJ alone would take the offshore operation (1 m): the config does not follow it
    first = TransformerGroup(22391, 4326, always_xy=True).transformers[0]
    assert "Carthage to WGS 84 (2)" in first.description and "offshore" in first.area_of_use.name


def test_false_origin_by_hand():
    """E 500 000, N 300 000 in Nord Tunisie = 40 gr N, 11 gr E = 36 deg, 9.9 deg on Carthage.

    To WGS 84 (EPSG:1130: -263, 6, 431 m), moves at this place: east = -dX sin(lon) + dY cos(lon)
    = 263 x 0.17193 + 6 x 0.98511 = 51.1 m. On the parallel: N1 cos(lat) = 6 386 140 x 0.80902 =
    5 166 500 m, so 51.1 / 5 166 500 rad = 0.000567 deg.
    North: -sin(lat) (dX cos(lon) + dY sin(lon)) + cos(lat) dZ = 0.58779 x 258.05 + 0.80902 x 431
    = 500.4 m; change of ellipsoid: (da f + a df) sin(2 lat) = about -331 m: 169 m, 0.00152 deg.
    """
    ((lon, lat),) = geo.to_wgs84([NORD], 22391)
    assert lon - 9.9 == pytest.approx(0.000567, rel=0.01)
    assert lat - 36.0 == pytest.approx(0.00152, rel=0.02)


def test_same_numbers_read_as_wgs84_are_460_m_away():
    a, b = (geo.to_wgs84([UTM], code)[0] for code in (22332, 32632))
    assert Geod(ellps="WGS84").inv(*a, *b)[2] == pytest.approx(460.0, rel=0.02)


def test_the_system_is_guessed_then_confirmed(tmp_path):
    for origin, code in ((NORD, 22391), (UTM, 22332)):
        doc, msp = drawing()
        polyline(msp, levels(origin, 2), "TN")
        polyline(msp, levels(origin, 3), "PROJET")
        path = save(doc, tmp_path)
        r, _ = one(path)
        assert r.meta["coordinates"]["epsg"] == code and r.meta["coordinates"]["assumed"]
        assert any("supposé" in f and str(code) in f for f in r.meta["flags"])
        r, _ = one(path, epsg=code)
        assert not r.meta["coordinates"]["assumed"]
        assert not any("supposé" in f for f in r.meta["flags"])
    r, _ = one(path, epsg=22391)  # UTM numbers are not in Tunisia with this code
    assert r.meta["coordinates"] is None and r.csv_text
    assert any("hors de Tunisie en EPSG:22391" in f for f in r.meta["flags"])
    assert "22391 (Carthage / Nord Tunisie" in refusal(path, epsg=22300)


def test_local_and_swapped_coordinates_give_no_map(tmp_path):
    doc, msp = drawing()
    for layer, column in (("TN", 2), ("PROJET", 3)):
        polyline(msp, levels((1000.0, 1000.0), column), layer)
    r, _ = one(save(doc, tmp_path))
    assert r.meta["coordinates"] is None and r.meta["length_m"] == 250.0
    assert any("coordonnées locales" in f for f in r.meta["flags"])
    doc, msp = drawing()
    for layer, column in (("TN", 2), ("PROJET", 3)):
        polyline(msp, [(y, x, z) for x, y, z in levels(UTM, column)], layer)
    r, _ = one(save(doc, tmp_path), epsg=22332)
    assert any("X et Y semblent inversés" in f for f in r.meta["flags"])


# Entities -----------------------------------------------------------------------------------------


def test_two_polylines_by_hand(tmp_path):
    doc, msp = drawing()
    polyline(msp, levels(NORD, 2), "VRD-Terrain naturel")
    polyline(msp, levels(NORD, 3)[::-1], "VRD-Projet")  # drawn in the other direction
    r, _ = one(save(doc, tmp_path), epsg=22391, reverse=True)
    assert values(r.csv_text) == [r[:4] for r in ROWS]
    assert parse_profile(r.csv_text).points[2].depth_m == 1.30
    assert r.meta["status"] == pi.TO_CHECK and "equipment" not in r.meta


def test_projet_with_fewer_vertices(tmp_path):
    """Pipe line drawn at its ends only, straight in plan: levels read on it, and said."""
    doc, msp = drawing()
    x, y = NORD
    polyline(msp, [(x, y, 100), (x + 40, y, 101), (x + 100, y, 102)], "TN")
    polyline(msp, [(x, y, 99), (x + 100, y, 100)], "PROJET")
    r, _ = one(save(doc, tmp_path))
    points = parse_profile(r.csv_text).points
    assert points[1].projet_m == 99.40 and points[1].depth_m == 1.60  # 99 + 40 x 1 %
    assert "entre deux sommets" in points[1].note and not points[0].note
    assert any("sens du dessin" in f for f in r.meta["flags"])


@pytest.mark.parametrize("shape", ["points", "blocks and lines", "2d polyline"])
def test_points_with_attributes(tmp_path, shape):
    doc, msp = drawing(units=0)
    name = point_block(doc)
    order = [3, 0, 4, 1, 2] if shape == "points" else range(5)
    for i in order:  # without a line, the numbers give the order
        n, _, tn, projet = ROWS[i]
        ref = msp.add_blockref(name, place(UTM, i), dxfattribs={"layer": "TOPO"})
        texts = {"NUMERO": f"P{n + 10}", "Z_TN": f"{tn:.2f}".replace(".", ",")}
        # one point with the depth instead of the pipe level: 102.00 - 1.30 = 100.70
        ref.add_auto_attribs(texts | ({"PROF": "1.30 m"} if n == 3 else {"Z_PROJET": str(projet)}))
    if shape == "blocks and lines":  # drawn from the end: the numbers give the direction
        for i in (3, 2, 1, 0):
            msp.add_line(place(UTM, i + 1), place(UTM, i), dxfattribs={"layer": "AXE"})
    elif shape == "2d polyline":
        msp.add_polyline2d([place(UTM, i) for i in range(5)], dxfattribs={"layer": "AXE"})
    r, _ = one(save(doc, tmp_path))
    assert values(r.csv_text) == [(n + 10, *v) for n, *v in ROWS]
    assert parse_profile(r.csv_text).points[2].note == "projet déduit : TN - profondeur"


def test_points_on_two_layers(tmp_path):
    doc, msp = drawing()
    for column, layer in ((2, "TN"), (3, "PROJET")):
        for p in levels(NORD, column):
            msp.add_point(p, dxfattribs={"layer": layer})
    r, _ = one(save(doc, tmp_path))
    assert values(r.csv_text) == [r[:4] for r in ROWS]
    assert any("ordre du fichier" in f for f in r.meta["flags"])
    # file order that goes back and forth: the order is unknown, no profile
    doc, msp = drawing()
    for column, layer in ((2, "TN"), (3, "PROJET")):
        for i in (0, 3, 1, 4, 2):
            msp.add_point(levels(NORD, column)[i], dxfattribs={"layer": layer})
    assert "allers et retours" in refusal(save(doc, tmp_path))


def test_symbols_and_bend_without_level(tmp_path):
    doc, msp = drawing()
    name = point_block(doc)
    for block in ("VENTOUSE_D60", "OSD", "ARBRE"):
        doc.blocks.new(block)
    x, y = NORD
    msp.add_lwpolyline([(x, y), (x + 30, y), (x + 30, y + 40), (x + 90, y + 40)],
                       dxfattribs={"layer": "CONDUITE"})  # fmt: skip
    for n, at in ((1, (x, y)), (2, (x + 30, y + 40)), (3, (x + 90, y + 40))):  # none at the bend
        msp.add_blockref(name, at, dxfattribs={"layer": "TOPO"}).add_auto_attribs(
            {"NUMERO": str(n), "Z_TN": str(100 + n), "Z_PROJET": str(99 + n)})  # fmt: skip
    msp.add_blockref("VENTOUSE_D60", (x + 32, y + 20))  # 2 m beside, PK 30 + 20
    msp.add_blockref("VENTOUSE_D60", (x + 60, y + 20))  # 20 m away: another pipe
    ref = msp.add_blockref("OSD", (x + 91, y + 40))
    ref.add_attrib("NOM", "OSD-6")
    msp.add_blockref("ARBRE", (x + 30, y))
    r, _ = one(save(doc, tmp_path))
    assert [p[1] for p in values(r.csv_text)] == [0.0, 70.0, 130.0]  # 30 + 40, + 60
    assert any("1 point(s) du tracé sans TN" in f for f in r.meta["flags"])
    assert [(e["name"], e["pk_approx_m"]) for e in r.meta["equipment"]] == [("Ventouse", 50.0)]
    assert r.meta["from"] == "" and r.meta["to"].startswith("OSD")
    route = r.meta["coordinates"]["route"]
    assert [p[0] for p in route] == [0.0, 30.0, 70.0, 130.0] and len(route[0]) == 3


def test_arc_by_hand(tmp_path):
    """Half circle of 20 m of diameter: bulge 1, length 10 pi = 31.42 m."""
    doc, msp = drawing()
    x, y = NORD
    msp.add_lwpolyline([(x, y, 1), (x + 20, y, 0), (x + 60, y, 0)], format="xyb")
    name = point_block(doc)
    for n, dx_m in ((1, 0), (2, 20), (3, 60)):
        msp.add_blockref(name, (x + dx_m, y)).add_auto_attribs(
            {"NUMERO": str(n), "Z_TN": "50", "Z_PROJET": "49"})  # fmt: skip
    r, _ = one(save(doc, tmp_path))
    assert [p[1] for p in values(r.csv_text)] == pytest.approx([0.0, 31.42, 71.42], abs=0.001)
    assert any("arcs" in f for f in r.meta["flags"])


def test_incomplete_levels(tmp_path):
    """Z = 0 on a vertex = level not given: the end of the pipe is missing, and it is said."""
    doc, msp = drawing()
    polyline(msp, levels(NORD, 2), "TN")
    pipe = levels(NORD, 3)
    polyline(msp, [*pipe[:4], (*pipe[4][:2], 0.0)], "PROJET")
    path = save(doc, tmp_path)
    r, _ = one(path)
    assert r.meta["status"] == pi.INCOMPLETE and r.meta["length_m"] == 200.0
    assert "50.00 derniers mètres" in r.meta["flags"][0]
    (tmp_path / "x.csv").write_text(r.csv_text, encoding="utf-8")
    assert scenarios.run_profile(tmp_path / "x.csv", epanet=False)[0].resolved.incomplete


# Choice, missing data -----------------------------------------------------------------------------


def test_several_pipes_and_layer_choice(tmp_path, capsys):
    doc, msp = drawing()
    east = (NORD[0] + 1000, NORD[1])
    for origin, zone in ((NORD, "A"), (east, "B")):
        polyline(msp, levels(origin, 2), f"{zone}-TN")
        polyline(msp, levels(origin, 3), f"{zone}-PROJET")
    for north in (500, 600):
        ends = [(NORD[0] + east_m, NORD[1] + north, 120) for east_m in (0, 90)]
        polyline(msp, ends, "COURBES")
    path, out = save(doc, tmp_path, "Plan 1.dxf"), tmp_path / "profiles"
    out.mkdir()
    foreign = {"generator": pi.GENERATOR, "source_pdf": "Plan 1.dxf", "csv": "pdf.csv"}
    (out / "pdf.meta.json").write_text(json.dumps(foreign), encoding="utf-8")
    (out / "pdf.csv").write_text("kept", encoding="utf-8")

    command = ["import-dxf", str(path), "--out", str(out), "--epsg", "22391"]
    names = {"Plan_1_01_A-TN_A-PROJET_dxf", "Plan_1_02_B-TN_B-PROJET_dxf", "pdf"}
    for _ in range(2):  # the second run replaces the files of the first
        assert main(command) == 0
        assert {p.stem for p in batch.list_profiles(out)} == names
    text = capsys.readouterr().out
    assert "« COURBES » (polyligne 3D, 2 tracés, 90 m au plus)" in text and "250.00 m" in text
    assert "EPSG:22391" in text and "14 m près" in text
    # another choice of layers is another profile; the former ones stay
    assert main([*command, "--layer", "a-projet"]) == 0
    assert {p.stem for p in batch.list_profiles(out)} == names | {"Plan_1_a-projet_dxf"}
    # import-pl replaces its own profile and leaves the DXF ones, even for the same source name
    results = [pi.ImportResult("Plan 1.dxf", "pdf", pi.OK, {"generator": pi.GENERATOR})]
    pi.write_results(results, out, lambda m: m.get("generator") == pi.GENERATOR)
    assert {p.stem for p in batch.list_profiles(out)} == names - {"pdf"} | {"Plan_1_a-projet_dxf"}
    assert "aucun tracé ni point sur le calque ABC" in refusal(path, layers=["ABC"])


def test_what_is_missing_is_said(tmp_path):
    doc, msp = drawing()
    polyline(msp, levels(NORD, 2), "TN")
    text = refusal(save(doc, tmp_path))
    assert "« TN » (polyligne 3D, 250 m) : absent du dessin : altitude projet\n" in text

    doc, msp = drawing()
    polyline(msp, levels(NORD, 3), "AEP")
    text = refusal(save(doc, tmp_path))
    assert "absent du dessin : TN et altitude projet" in text and "--projet-layer" in text
    assert "AEP : 1 × polyligne 3D, 250 m" in text

    doc, msp = drawing()
    polyline(msp, levels(NORD, 2), "0")
    polyline(msp, levels(NORD, 3), "AEP")
    path = save(doc, tmp_path)
    r, _ = one(path, tn_layer="0", projet_layer="aep")
    assert values(r.csv_text) == [r[:4] for r in ROWS]
    assert "inversés" in refusal(path, tn_layer="AEP", projet_layer="0")
    assert "même calque" in refusal(path, tn_layer="AEP", projet_layer="AEP")


def test_flat_drawing_dwg_and_damaged_file(tmp_path, capsys):
    doc, msp = drawing()
    msp.add_lwpolyline([place(NORD, i) for i in range(5)])
    polyline(msp, [(*place(NORD, i), 0) for i in range(5)], "TN")
    assert "dessin en 2D" in refusal(save(doc, tmp_path))
    assert "aucun tracé ni point" in refusal(save(drawing()[0], tmp_path))

    dwg = tmp_path / "plan.dwg"
    dwg.write_bytes(b"AC1032" + bytes(50))
    for path in (dwg, dwg.rename(tmp_path / "renamed.dxf")):
        if path.is_file():
            assert "ODA File Converter" in refusal(path)
    for content in (b"", b"\x00\x01 not a drawing", b"  0\nSECTION\n  2\nENT"):
        bad = tmp_path / "bad.dxf"
        bad.write_bytes(content)
        assert re.search("DXF lisible|aucun tracé", refusal(bad)), content
    out = tmp_path / "out"
    assert main(["import-dxf", str(bad), "--out", str(out)]) == 1
    assert main(["import-dxf", str(tmp_path / "absent.dxf")]) == 2
    err = capsys.readouterr().err
    assert "aucun profil écrit" in err and "introuvable" in err and not out.exists()


def test_units(tmp_path):
    """Header in mm: survey in metres (frequent), real mm, and a place that cannot tell."""

    def plan(k, origin):
        doc, msp = drawing(units=4)
        for layer, column in (("TN", 2), ("PROJET", 3)):
            polyline(msp, [[k * c for c in p] for p in levels(origin, column)], layer)
        return save(doc, tmp_path)

    r, _ = one(plan(1, NORD))
    assert r.meta["length_m"] == 250.0 and any("mètres retenus" in f for f in r.meta["flags"])
    r, _ = one(plan(1000, NORD))
    assert values(r.csv_text) == [r[:4] for r in ROWS] and r.meta["coordinates"]["epsg"] == 22391
    path = plan(1000, (500.0, 500.0))
    assert "--unit" in refusal(path)
    assert one(path, unit="mm")[0].meta["length_m"] == 250.0


# Batch and Studio ---------------------------------------------------------------------------------


def test_imported_profile_in_batch_and_studio(tmp_path):
    profiles, out = tmp_path / "profiles", tmp_path / "outputs"
    doc, _ = draw_profile(load_profile(DEMO), NORD, "polylines")
    dx.import_file(save(doc, tmp_path), profiles, epsg=22391)
    doc, _ = draw_profile(load_profile(DEMO), (1000.0, 1000.0), "blocks")
    dx.import_file(save(doc, tmp_path, "local.dxf"), profiles)
    res = batch.run_batch(profiles, out, date="2026-12-04")
    assert res.count("done") == 2 and res.count("error") == 0
    net = NetworkData(out, profiles, tmp_path / "absent")
    d = net.profile("plan_dxf")
    m = d["map"]
    assert m["epsg"] == 22391 and m["accuracy_m"] == 14.0 and not m["assumed"]
    pks = [p[0] for p in m["route"]]
    assert pks[0] == d["points"]["pk"][0] and pks[-1] == d["points"]["pk"][-1]
    assert "x_m" not in json.dumps(m)  # the plan coordinates stay in the meta.json
    assert net.profile("local_dxf")["map"] is None
    base = net.index()["map"]["basemap"]
    assert "openstreetmap.org" in base["tile_url"] and "OpenStreetMap" in base["consent"]


def test_damaged_coordinates_give_no_map(tmp_path):
    from hydra_etudes.m10_reseau.studio import map_contract

    for bad in (None, {}, {"coordinates": None}, {"coordinates": {"route": [[0, 1]]}},
                {"coordinates": {"route": [[0.0, 9.9, 36.0], [1.0, "x", 36.0]]}}):  # fmt: skip
        assert map_contract(bad) is None


def test_no_tile_without_a_click():
    """The tile server is named in the config only, and the pages ask for a tile in one place."""
    js = api.STUDIO_DIR / "js"
    assert "openstreetmap" not in "".join(
        p.read_text(encoding="utf-8").lower()
        for p in (*js.rglob("*.js"), *api.STUDIO_DIR.glob("*.html"), *js.parent.rglob("*.css"))
    )
    text = (js / "viz" / "routemap.js").read_text(encoding="utf-8")
    assert text.count("tile_url") == 1
    assert "if (!background) return" in text
