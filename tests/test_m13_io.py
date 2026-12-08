"""M13 R2: imports / exports (spec_M13 §8). Small synthetic files built in tmp_path, hand values:
3-4-5 triangles in EPSG 22391 (lengths 500 / 400 / 300 m), ids, names, coordinates within 1 cm."""

import json
import math
import sqlite3
import struct

import ezdxf
import pytest
import shapefile
import wntr

from hydra_etudes.config import load_config
from hydra_etudes.m1b_epanet import _run_epanet
from hydra_etudes.m10_reseau import geo
from hydra_etudes.m13_reseau import io_gis, io_inp, pains
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.validation_registry import m13_inp_round_trip_adapter, m13_pains_adapter

X0, Y0 = 500000.0, 400000.0
# A -> B (300, 400: 500 m) -> C (+400 north: 400 m); C -> D (+300 east: 300 m)
A, B, C, D = (X0, Y0), (X0 + 300, Y0 + 400), (X0 + 300, Y0 + 800), (X0 + 600, Y0 + 800)
CM = 0.01
GAMMA_W = load_config("materials")["water"]["unit_weight_kn_m3"]


def _lonlat(*xy):
    return geo.to_wgs84(list(xy), 22391)


def _kml_text(lines, points=()):
    def coords(pts):
        return " ".join(f"{lo!r},{la!r},0" for lo, la in pts)

    body = "".join(
        f"<Placemark><name>{n}</name><LineString><coordinates>{coords(c)}</coordinates>"
        "</LineString></Placemark>" for n, c in lines
    ) + "".join(
        f"<Placemark><name>{n}</name><ExtendedData>"
        + "".join(f'<Data name="{k}"><value>{v}</value></Data>' for k, v in data.items())
        + f"</ExtendedData><Point><coordinates>{coords([c])}</coordinates></Point></Placemark>"
        for n, c, data in points
    )
    return ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2">'
            f"<Document><Folder>{body}</Folder></Document></kml>")


def _drawn_project():
    """R (reservoir, head 254 m) -> N1 -> N2 -> N3, one interior vertex on the first pipe."""
    p = m.new_project("essai")
    p, r, _ = m.add_node(p, "reservoir", xy=A, props={"elevation_m": 250.0, "head_m": 254.0})
    p, n1, _ = m.add_node(p, "junction", xy=C, props={"elevation_m": 220.0, "demand_m3_s": 0.002})
    p, n2, _ = m.add_node(p, "junction", xy=D, props={"elevation_m": 215.5})
    p, n3, _ = m.add_node(p, "air_valve", xy=(X0 + 600, Y0 + 1200), props={"elevation_m": 230.0})
    p, _, _ = m.add_pipe(p, r, n1, vertices_xy=[B], de_mm=125, pn_bar=10)
    p, _, _ = m.add_pipe(p, n1, n2, de_mm=90, pn_bar=16, length_study_m=310.0)
    p, _, _ = m.add_pipe(p, n2, n3, status="closed")
    return p


def _same(a: m.Project, b: m.Project, xy_tol=CM):
    """Same ids, names, kinds, geometry (<= 1 cm) and values (relative 1e-9)."""
    assert set(a.nodes) == set(b.nodes) and set(a.pipes) == set(b.pipes)
    for nid, n in a.nodes.items():
        o = b.nodes[nid]
        assert (o.name, o.kind, o.ends) == (n.name, n.kind, n.ends)
        assert math.dist((n.point.x, n.point.y), (o.point.x, o.point.y)) <= xy_tol
        assert set(o.props) == set(n.props)
        for k, sv in n.props.items():
            want = sv.value if isinstance(sv.value, str) else pytest.approx(sv.value, rel=1e-9)
            assert o.props[k].value == want
            assert o.props[k].source == "import"
    for pid, p in a.pipes.items():
        o = b.pipes[pid]
        assert (o.name, o.from_node, o.to_node) == (p.name, p.from_node, p.to_node)
        assert len(o.vertices) == len(p.vertices)
        for u, v in zip(p.vertices, o.vertices, strict=True):
            assert math.dist((u.x, u.y), (v.x, v.y)) <= xy_tol
        for k in ("material", "de_mm", "pn_bar", "di_m", "roughness_m", "hw_c", "status"):
            want = getattr(p, k).value
            got = getattr(o, k).value
            assert got == (want if isinstance(want, str) else pytest.approx(want, rel=1e-9)), k
        assert o.length_m == pytest.approx(p.length_m, abs=CM)
        assert o.length_is_study == p.length_is_study


# --------------------------------------------------------------------------- #
# KML / KMZ
# --------------------------------------------------------------------------- #


def test_kml_paths_and_placemarks_hand_lengths(tmp_path):
    f = tmp_path / "trace.kml"
    f.write_text(_kml_text(
        [("Conduite 1", _lonlat(A, B, C)), ("Conduite 2", _lonlat(C, D))],
        [("R1", _lonlat(A)[0], {"type": "reservoir", "charge_m": 254})],
    ), encoding="utf-8")  # fmt: skip
    proj, steps, warnings = io_gis.import_kml(f)
    assert proj.crs_epsg == 22391 and len(proj.pipes) == 2
    assert len(proj.nodes) == 3  # R1 (snapped at A), C shared by both paths, D
    p1, p2 = sorted(proj.pipes.values(), key=lambda p: p.name)
    assert (p1.name, p2.name) == ("Conduite 1", "Conduite 2")
    assert float(p1.length_geom_m.value) == pytest.approx(900.0, abs=CM)  # 500 + 400
    assert float(p2.length_geom_m.value) == pytest.approx(300.0, abs=CM)
    assert len(p1.vertices) == 3 and p1.to_node == p2.from_node
    r = proj.nodes[p1.from_node]
    assert (r.name, r.kind, r.props["head_m"].value, r.props["head_m"].source) == (
        "R1", "reservoir", 254.0, "import")
    assert math.dist((r.point.x, r.point.y), A) <= CM
    assert any(s.id.endswith(".L_geom") for s in steps)
    assert all(c.source in ("import", "demo", "calc") for c in proj.history)


def test_kml_without_path_is_refused_in_french(tmp_path):
    f = tmp_path / "vide.kml"
    f.write_text(_kml_text([]), encoding="utf-8")
    with pytest.raises(io_gis.NetworkFileError, match="Fichier KML sans tracé"):
        io_gis.import_kml(f)


def test_kmz_round_trip_keeps_ids_geometry_values(tmp_path):
    p = _drawn_project()
    out = io_gis.export_kml(p, tmp_path / "reseau.kmz", colours={"pipe-1": "ff0000ff"})
    back = io_gis.import_kml(out).project
    _same(p, back)
    assert "ff0000ff" in __import__("zipfile").ZipFile(out).read("doc.kml").decode()


# --------------------------------------------------------------------------- #
# GeoJSON
# --------------------------------------------------------------------------- #


def test_geojson_round_trip(tmp_path):
    p = _drawn_project()
    back = io_gis.import_geojson(io_gis.export_geojson(p, tmp_path / "r.geojson")).project
    _same(p, back)


def test_geojson_foreign_fields_and_catalogue(tmp_path):
    a, b = _lonlat(A, B)
    data = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [a, b]},
         "properties": {"NOM": "AEP-1", "DN": 110, "PN": 10, "MATERIAU": "PE100", "Remarque": "x"}},
    ]}  # fmt: skip
    f = tmp_path / "ext.geojson"
    f.write_text(json.dumps(data), encoding="utf-8")
    proj, _, warnings = io_gis.import_geojson(f)
    (pipe,) = proj.pipes.values()
    assert pipe.name == "AEP-1" and pipe.de_mm.value == 110 and pipe.de_mm.source == "import"
    assert pipe.di_m.source == "calc"  # catalogue PE100 SDR17: 110 - 2 x 6.6 = 96.8 mm
    assert float(pipe.di_m.value) == pytest.approx(0.0968, rel=0.01)
    assert float(pipe.length_geom_m.value) == pytest.approx(500.0, abs=CM)
    assert len(proj.nodes) == 2  # both ends created
    assert any("remarque" in w for w in warnings)


def test_local_project_cannot_go_to_wgs84(tmp_path):
    p = m.new_project("local", local=True)
    with pytest.raises(io_gis.NetworkFileError, match="sans système de coordonnées"):
        io_gis.export_geojson(p, tmp_path / "x.geojson")


def test_unknown_format_and_bad_kind(tmp_path):
    with pytest.raises(io_gis.NetworkFileError, match="non pris en charge"):
        io_gis.import_file(tmp_path / "a.xyz")
    a = _lonlat(A)[0]
    f = tmp_path / "k.geojson"
    f.write_text(json.dumps({"type": "Feature", "geometry": {"type": "Point", "coordinates": a},
                             "properties": {"type": "volcan"}}), encoding="utf-8")  # fmt: skip
    with pytest.raises(io_gis.NetworkFileError, match="type 'volcan' inconnu"):
        io_gis.import_file(f)


# --------------------------------------------------------------------------- #
# Shapefile
# --------------------------------------------------------------------------- #


def test_shapefile_round_trip_in_project_crs(tmp_path):
    p = _drawn_project()
    files = io_gis.export_shapefile(p, tmp_path / "reseau")
    assert [f.name for f in files] == ["reseau_noeuds.shp", "reseau_conduites.shp"]
    assert geo.epsg_of_wkt(files[0].with_suffix(".prj").read_text()) == 22391
    back = io_gis.import_shapefile(files).project
    _same(p, back, xy_tol=1e-6)  # same CRS: coordinates written as they are


def test_shapefile_of_another_tool_snaps_ends(tmp_path):
    """Two lines whose ends are 0.3 m apart (snap tolerance 0.5 m): one shared node."""
    shp = tmp_path / "ext.shp"
    with shapefile.Writer(str(shp), shapeType=shapefile.POLYLINE) as w:
        w.field("DN", "N", 10, 0)
        w.line([[list(A), list(B)]])
        w.record(90)
        w.line([[[B[0] + 0.3, B[1]], list(C)]])
        w.record(90)
    imp = io_gis.import_shapefile(shp, crs_epsg=22391)
    assert len(imp.project.pipes) == 2 and len(imp.project.nodes) == 3
    assert any("non indiqué" in w for w in imp.warnings)  # no .prj: CRS of the project assumed
    p1, p2 = imp.project.pipes.values()
    assert p1.to_node == p2.from_node


def test_wgs84_shapefile_is_projected(tmp_path):
    shp = tmp_path / "gps.shp"
    with shapefile.Writer(str(shp), shapeType=shapefile.POINT) as w:
        w.field("NOM", "C", 10)
        w.point(*_lonlat(D)[0])
        w.record("PT")
    shp.with_suffix(".prj").write_text(geo.wkt_of_epsg(4326, esri=True))
    (node,) = io_gis.import_shapefile(shp).project.nodes.values()
    assert math.dist((node.point.x, node.point.y), D) <= CM


# --------------------------------------------------------------------------- #
# GeoPackage
# --------------------------------------------------------------------------- #


def test_geopackage_round_trip(tmp_path):
    p = _drawn_project()
    out = io_gis.export_geopackage(p, tmp_path / "reseau.gpkg")
    con = sqlite3.connect(out)
    tables = con.execute("SELECT table_name, srs_id FROM gpkg_geometry_columns").fetchall()
    con.close()
    assert sorted(tables) == [("conduites", 22391), ("noeuds", 22391)]
    _same(p, io_gis.import_geopackage(out).project, xy_tol=1e-9)


def test_wkb_reader_hand_blobs():
    # big endian 2D point; little endian LINESTRING Z (ISO 1002); envelope [minx maxx miny maxy]
    point = struct.pack(">BIdd", 0, 1, 1.5, -2.0)
    assert io_gis.wkb_read(point) == ("point", [[(1.5, -2.0)]])
    line = struct.pack("<BII", 1, 1002, 2) + struct.pack("<ddd", 0, 0, 9) + struct.pack(
        "<ddd", 3, 4, 9)
    blob = b"GP" + bytes([0, 0b011]) + struct.pack("<i", 22391) + struct.pack("<4d", 0, 3, 0, 4)
    srs, kind, parts = io_gis.gpkg_read(blob + line)
    assert (srs, kind, parts) == (22391, "line", [[(0.0, 0.0), (3.0, 4.0)]])
    multi = struct.pack("<BII", 1, 5, 2) + struct.pack("<BII", 1, 2, 2) + struct.pack(
        "<4d", 0, 0, 1, 1) + struct.pack("<BII", 1, 2, 2) + struct.pack("<4d", 1, 1, 2, 2)
    assert io_gis.wkb_read(multi) == ("line", [[(0, 0), (1, 1)], [(1, 1), (2, 2)]])
    own = io_gis.gpkg_blob(22391, "line", [(0.0, 0.0), (3.0, 4.0)])
    assert io_gis.gpkg_read(own) == (22391, "line", [[(0.0, 0.0), (3.0, 4.0)]])


# --------------------------------------------------------------------------- #
# DXF (M10 importer)
# --------------------------------------------------------------------------- #


def test_dxf_polylines_and_numbered_blocks(tmp_path):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    blk = doc.blocks.new("PT")
    blk.add_attdef("NUMERO", (0, 0))
    blk.add_attdef("TN", (0, 1))
    msp.add_lwpolyline([A, B, C], dxfattribs={"layer": "AEP"})
    msp.add_lwpolyline([C, D], dxfattribs={"layer": "AEP"})
    msp.add_blockref("PT", C).add_auto_attribs({"NUMERO": "12", "TN": "218,40"})
    f = tmp_path / "plan.dxf"
    doc.saveas(f)
    proj = io_gis.import_dxf(f).project
    assert len(proj.pipes) == 2 and len(proj.nodes) == 3
    lengths = sorted(float(p.length_geom_m.value) for p in proj.pipes.values())
    assert lengths == pytest.approx([300.0, 900.0], abs=CM)
    (c,) = [n for n in proj.nodes.values() if n.name == "12"]
    assert c.props["elevation_m"].value == pytest.approx(218.40)
    assert c.props["elevation_m"].source == "import"


def test_dxf_synoptic_round_trip_names_geometry_levels(tmp_path):
    p = _drawn_project()
    back = io_gis.import_dxf(io_gis.export_dxf(p, tmp_path / "synoptique.dxf")).project
    names = {n.name: n for n in back.nodes.values()}
    for n in p.nodes.values():
        o = names[n.name]
        assert math.dist((n.point.x, n.point.y), (o.point.x, o.point.y)) <= CM
        assert o.props["elevation_m"].value == pytest.approx(n.props["elevation_m"].value)
    geo_l = sorted(round(float(x.length_geom_m.value), 2) for x in back.pipes.values())
    assert geo_l == sorted(round(float(x.length_geom_m.value), 2) for x in p.pipes.values())


# --------------------------------------------------------------------------- #
# EPANET INP
# --------------------------------------------------------------------------- #

PRV_INP = """[TITLE]
synthetic PRV network
[JUNCTIONS]
 J1 50 0
 J2 48 0
 J3 40 4
[RESERVOIRS]
 R1 130
[PIPES]
 P1 R1 J1 500 150 130 0 Open
 P2 J2 J3 300 100 130 0 Open
[VALVES]
 V1 J1 J2 100 PRV 30 0
[COORDINATES]
 R1 0 0
 J1 500 0
 J2 510 0
 J3 810 0
[VERTICES]
 P2 600 50.25
 P2 700 -50.5
[OPTIONS]
 Units LPS
 Headloss H-W
[TIMES]
 Duration 0
[END]
"""


def test_inp_with_prv_import_export(tmp_path):
    src = tmp_path / "prv.inp"
    src.write_text(PRV_INP, encoding="utf-8")
    proj, _, warnings = io_inp.import_inp(src)
    assert proj.crs_epsg is None and any("projet local" in w for w in warnings)
    names = {n.name: n for n in proj.nodes.values()}
    v = names["V1"]
    assert v.kind == "valve" and v.ends == (names["J1"].id, names["J2"].id)
    assert v.props["valve_type"].value == "PRV"
    assert v.props["diameter_m"].value == pytest.approx(0.100)
    assert v.props["pressure_setting_kpa"].value == pytest.approx(30 * GAMMA_W)  # 300 kPa
    assert {sv.source for n in proj.nodes.values() for sv in n.props.values()} == {"import"}
    p2 = next(p for p in proj.pipes.values() if p.name == "P2")
    assert p2.length_m == 300.0 and p2.length_is_study and float(p2.di_m.value) == 0.1
    assert [(q.x, q.y) for q in p2.vertices[1:-1]] == [(600.0, 50.25), (700.0, -50.5)]
    assert p2.hw_c.value == 130 and p2.hw_c.source == "import"
    assert names["J3"].props["demand_m3_s"].value == pytest.approx(0.004)

    out = io_inp.read_wntr(io_inp.export_inp(proj, tmp_path / "copie.inp"))
    link = out.get_link("V1")
    assert (link.valve_type, link.diameter, link.initial_setting) == ("PRV", 0.1, 30.0)
    assert out.get_link("P2").vertices == [(600.0, 50.25), (700.0, -50.5)]
    p_before = _run_epanet(io_inp.read_wntr(src)).node["pressure"]
    p_after = _run_epanet(out).node["pressure"]
    assert p_before.loc[0, "J2"] == pytest.approx(30.0, abs=0.01)  # PRV active: 30 m downstream
    assert p_after.loc[0, "J2"] == pytest.approx(p_before.loc[0, "J2"], abs=0.001)


def test_inp_export_follows_model_changes(tmp_path):
    src = tmp_path / "prv.inp"
    src.write_text(PRV_INP, encoding="utf-8")
    proj = io_inp.import_inp(src).project
    v1 = next(n.id for n in proj.nodes.values() if n.name == "V1")
    proj = m.set_value(proj, v1, "pressure_setting_kpa", 25 * GAMMA_W)
    out = io_inp.read_wntr(io_inp.export_inp(proj, tmp_path / "c.inp"))
    assert out.get_link("V1").initial_setting == pytest.approx(25.0)
    assert _run_epanet(out).node["pressure"].loc[0, "J2"] == pytest.approx(25.0, abs=0.01)


def test_drawn_project_to_inp_runs(tmp_path):
    p = _drawn_project()
    wn = io_inp.read_wntr(io_inp.export_inp(p, tmp_path / "dessin.inp"))
    assert wn.options.hydraulic.inpfile_units == "LPS"
    assert wn.get_link("P2").length == 310.0  # study length
    assert wn.get_link("P3").initial_status == wntr.network.LinkStatus.Closed
    head = _run_epanet(wn).node["head"].loc[0]
    assert head["N1"] == pytest.approx(254.0)  # the reservoir, first node drawn: name N1
    assert head["N2"] < 254.0  # demand 2 L/s at N2 through P1
    bc = m.add_node(p, "bc", xy=(X0, Y0 - 100))[0]
    with pytest.raises(io_gis.NetworkFileError, match="sans équivalent EPANET"):
        io_inp.export_inp(bc, tmp_path / "x.inp")


@pytest.mark.parametrize("name", ["Net1", "Net3"])
def test_net1_net3_round_trip(name):
    rt = io_inp.inp_round_trip(io_inp.library_inp(name))
    assert rt.ids_kept and rt.same_results and rt.coordinates_kept, rt
    assert rt.head_diff_max_m <= 0.01 and rt.xy_diff_max_m <= 0.01


def test_inp_json_project_keeps_epanet_data():
    proj = io_inp.import_inp(io_inp.library_inp("Net1")).project
    again = m.from_json(m.to_json(proj))
    assert again == proj and again.epanet["controls"]
    pump = next(n for n in again.nodes.values() if n.kind == "pump")
    assert pump.name == "9" and len(pump.props["head_curve"].value) == 1


def test_bad_inp_is_refused_in_french(tmp_path):
    f = tmp_path / "faux.inp"
    f.write_text("[PIPES]\n P1 A B 100 100 100\n[END]\n", encoding="utf-8")
    with pytest.raises(io_gis.NetworkFileError, match="Fichier INP illisible"):
        io_inp.import_inp(f)


# --------------------------------------------------------------------------- #
# ref_09 adapters
# --------------------------------------------------------------------------- #


def test_ref09_adapters_green():
    rt = m13_inp_round_trip_adapter({"models": ["Net1", "Net3"]})
    assert rt["same_results"] is None and rt["coordinates_kept"] is None, rt["_notes"]
    pains_out = m13_pains_adapter({})
    assert pains_out["valve_properties_in_inp"] is None
    assert pains_out["reuse_existing_data"] is None
    assert "dem_elevation_extraction" not in pains_out  # later steps (R4): grey


def test_pains_files_are_synthetic(tmp_path):
    shp, kml = pains.existing_files(tmp_path)
    assert shp.exists() and kml.exists()
    assert "V_PRV" in pains.valves_inp()
