"""Known pains of other tools (QWater / Giswater / EPANET users) turned into checks (ref_09
`known_pains_of_other_tools`). Each function builds its own small synthetic files in a temporary
folder (no private data) and returns None when the pain cannot happen in Hydra, else the reason.

Step R2: valve_properties_in_inp, reuse_existing_data. Step R3: auto_naming_500_pipes,
units_explicit. Step R4: dem_elevation_extraction. The other pains come with later steps.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

from hydra_etudes.m13_reseau import elevation, io_gis, io_inp, naming, topology, units
from hydra_etudes.m13_reseau import model as m

# Small network: reservoir -> pipe -> one valve of each kind in series -> pipe -> demand. SI (LPS).
VALVES = {  # id: (type, diameter [m], setting in INP units: m for PRV / PSV / PBV, L/s FCV, - TCV)
    "V_PRV": ("PRV", 0.150, 35.0),
    "V_PSV": ("PSV", 0.125, 20.0),
    "V_PBV": ("PBV", 0.100, 2.5),
    "V_FCV": ("FCV", 0.100, 12.0),
    "V_TCV": ("TCV", 0.080, 4.0),
}


def valves_inp() -> str:
    """INP text: R1 (head 120 m) - P1 - J0 - V_PRV - J1 - V_PSV - J2 ... - J5 - P2 - J6 (5 L/s)."""
    names = list(VALVES)
    junctions = [f"J{i}" for i in range(len(names) + 2)]
    lines = ["[TITLE]", "Hydra ref_09 valve_properties_in_inp (synthetic)", "[JUNCTIONS]"]
    lines += [f" {j} 50 {5 if j == junctions[-1] else 0}" for j in junctions]
    lines += ["[RESERVOIRS]", " R1 120", "[PIPES]", " P1 R1 J0 100 200 130 0 Open",
              f" P2 {junctions[-2]} {junctions[-1]} 100 200 130 0 Open", "[VALVES]"]  # fmt: skip
    for i, v in enumerate(names):
        t, dia, setting = VALVES[v]
        lines.append(f" {v} {junctions[i]} {junctions[i + 1]} {dia * 1000:g} {t} {setting:g} 0")
    lines += ["[COORDINATES]", " R1 0 0"]
    lines += [f" {j} {100 * (i + 1)} 0" for i, j in enumerate(junctions)]
    lines += ["[OPTIONS]", " Units LPS", " Headloss H-W", "[TIMES]", " Duration 0", "[END]"]
    return "\n".join(lines) + "\n"


def valve_properties_in_inp() -> str | None:
    """PRV / PSV / PBV / FCV / TCV: type, setting and diameter unchanged through import -> model
    -> export INP; the model holds the setting in SI (kPa, m3/s)."""
    gamma = io_inp._gamma_w()
    wrong: list[str] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "vannes.inp"
        src.write_text(valves_inp(), encoding="utf-8")
        project = io_inp.import_inp(src).project
        out = io_inp.read_wntr(io_inp.export_inp(project, Path(tmp) / "copie.inp"))
    by_name = {n.name: n for n in project.nodes.values() if n.kind == "valve"}
    for v, (t, dia, setting) in VALVES.items():
        node, link = by_name.get(v), out.get_link(v) if v in out.link_name_list else None
        if node is None or link is None:
            wrong.append(f"{v} perdue")
            continue
        model_setting = {
            "PRV": ("pressure_setting_kpa", setting * gamma), "PSV": ("pressure_setting_kpa",
            setting * gamma), "PBV": ("pressure_setting_kpa", setting * gamma),
            "FCV": ("flow_setting_m3_s", setting / 1000.0), "TCV": ("loss_coefficient", setting),
        }[t]  # fmt: skip
        got = node.props[model_setting[0]].value
        if not math.isclose(float(got), model_setting[1], rel_tol=1e-9):  # type: ignore[arg-type]
            wrong.append(f"{v} : modèle {model_setting[0]} {got} au lieu de {model_setting[1]}")
        written = link.initial_setting * (1000.0 if t == "FCV" else 1.0)
        if (link.valve_type != t or not math.isclose(link.diameter, dia, rel_tol=1e-9)
                or not math.isclose(written, setting, rel_tol=1e-9)):  # fmt: skip
            wrong.append(f"{v} : relu {link.valve_type} D {link.diameter} m consigne {written}")
        if any(node.props[k].source != "import" for k in node.props):
            wrong.append(f"{v} : source autre que « import »")
    return "; ".join(wrong) or None


def existing_files(folder: Path) -> tuple[Path, Path]:
    """A Shapefile of 3 pipes and a KML of 2 paths, written by another tool (foreign field names:
    DN, PN, MATERIAU, NOM), in EPSG 22391 / WGS 84. Lengths by construction: 500, 300, 400 m
    (Shapefile, 3-4-5 triangles) and 500, 500 m (KML)."""
    import shapefile

    from hydra_etudes.m10_reseau import geo

    x0, y0 = 500000.0, 400000.0
    shp = folder / "existant.shp"
    with shapefile.Writer(str(shp), shapeType=shapefile.POLYLINE, encoding="utf-8") as w:
        for f in (("NOM", "C", 20, 0), ("DN", "N", 10, 0), ("PN", "N", 10, 0),
                  ("MATERIAU", "C", 20, 0), ("PROPRIO", "C", 20, 0)):  # fmt: skip
            w.field(*f)
        w.line([[[x0, y0], [x0 + 300, y0 + 400]]])
        w.record("T1", 110, 10, "PE100", "commune")
        w.line([[[x0 + 300, y0 + 400], [x0 + 600, y0 + 400]]])
        w.record("T2", 90, 10, "PE100", "commune")
        w.line([[[x0 + 600, y0 + 400], [x0 + 600, y0 + 800]]])
        w.record("T3", 63, 16, "PE100", "commune")
    shp.with_suffix(".prj").write_text(geo.wkt_of_epsg(22391, esri=True), encoding="utf-8")
    route = geo.to_wgs84([(x0, y0 - 1000), (x0 + 300, y0 - 600), (x0 + 600, y0 - 200)], 22391)
    coords = " ".join(f"{lo!r},{la!r},0" for lo, la in route)
    halves = [" ".join(coords.split()[:2]), " ".join(coords.split()[1:])]
    marks = "".join(
        f"<Placemark><name>K{i}</name><ExtendedData><Data name=\"DN\"><value>110</value></Data>"
        f"<Data name=\"PN\"><value>10</value></Data><Data name=\"MATERIAU\"><value>PE100</value>"
        f"</Data></ExtendedData><LineString><coordinates>{c}"
        "</coordinates></LineString></Placemark>"
        for i, c in enumerate(halves, start=1)
    )  # fmt: skip
    kml = folder / "existant.kml"
    kml.write_text('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/'
                   f'kml/2.2"><Document>{marks}</Document></kml>', encoding="utf-8")  # fmt: skip
    return shp, kml


def reuse_existing_data() -> str | None:
    """Existing pipes of a Shapefile and of a KML become model pipes without retyping: names,
    DE / PN / material read, Di from the catalogue, lengths from the geometry, shared ends
    joined."""
    wrong: list[str] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        shp, kml = existing_files(Path(tmp))
        a = io_gis.import_shapefile(shp).project
        b = io_gis.import_kml(kml).project
    want = {"T1": (110, 10, 500.0), "T2": (90, 10, 300.0), "T3": (63, 16, 400.0),
            "K1": (110, 10, 500.0), "K2": (110, 10, 500.0)}  # fmt: skip
    pipes = {p.name: p for proj in (a, b) for p in proj.pipes.values()}
    for name, (de, pn, length) in want.items():
        p = pipes.get(name)
        if p is None:
            wrong.append(f"{name} absente")
            continue
        if (p.de_mm.value, p.pn_bar.value, p.material.value) != (de, pn, "PE100") or any(
            getattr(p, k).source != "import" for k in ("de_mm", "pn_bar", "material")
        ):
            wrong.append(f"{name} : DE {p.de_mm.value} PN {p.pn_bar.value} {p.material.value}")
        if p.di_m.source != "calc":
            wrong.append(f"{name} : Di hors catalogue")
        if abs(float(p.length_geom_m.value) - length) > 0.01:  # type: ignore[arg-type]
            wrong.append(f"{name} : L {p.length_geom_m.value} m au lieu de {length}")
    if len(a.nodes) != 4 or len(b.nodes) != 3:
        wrong.append(f"nœuds {len(a.nodes)} / {len(b.nodes)} au lieu de 4 / 3 (extrémités "
                     "communes)")  # fmt: skip
    return "; ".join(wrong) or None


# --------------------------------------------------------------------------- #
# Step R3: automatic names, explicit units
# --------------------------------------------------------------------------- #

MAIN, BRANCH = 100, 4  # 100 main pipes, a branch of 4 pipes at each main node: 500 pipes


def network_500() -> m.Project:
    """Synthetic tree of 500 pipes (EPSG 22391): reservoir R at (500000, 400000), main line of 100
    pipes eastwards every 50 m, at each main node a branch of 4 pipes northwards every 30 m.
    Objects are created in a scrambled order (branch tips first) so that the names given at
    creation are not in flow order. Elevations 300 m at R, minus 0.1 m per main pipe, minus 0.5 m
    per branch pipe; DE 110 PN 10 PE100 typed by the user."""
    x0, y0 = 500000.0, 400000.0
    pts: dict[tuple[int, int], tuple[float, float, float]] = {(0, 0): (x0, y0, 300.0)}
    for i in range(1, MAIN + 1):
        for j in range(BRANCH + 1):
            pts[(i, j)] = (x0 + 50.0 * i, y0 + 30.0 * j, 300.0 - 0.1 * i - 0.5 * j)
    keys = sorted(pts, key=lambda k: (-k[1], (k[0] * 37) % (MAIN + 1), k[0]))
    p = m.new_project("ref_09 auto_naming_500_pipes (synthétique)")
    ids: dict[tuple[int, int], str] = {}
    for key in keys:
        x, y, z = pts[key]
        kind, props = (
            ("reservoir", {"elevation_m": z, "head_m": z + 20.0})
            if key == (0, 0)
            else ("junction", {"elevation_m": z, "demand_m3_s": 0.0001})
        )
        p, ids[key], _ = m.add_node(p, kind, xy=(x, y), props=props)  # type: ignore[arg-type]
    links = [((i - 1, 0), (i, 0)) for i in range(1, MAIN + 1)]
    links += [((i, j - 1), (i, j)) for i in range(1, MAIN + 1) for j in range(1, BRANCH + 1)]
    for a, b in sorted(links, key=lambda ab: (-ab[1][1], (ab[1][0] * 53) % (MAIN + 1))):
        p, _, _ = m.add_pipe(p, ids[a], ids[b], de_mm=110, pn_bar=10, material="PE100")
    return p


def auto_naming_500_pipes() -> str | None:
    """500 pipes named automatically in flow order from the reservoir: N1 = reservoir, every pipe
    Pk feeds node N(k+1) (tree), every node numbered after its upstream node, no duplicate, every
    name automatic, history records each renaming."""
    p = network_500()
    out = naming.renumber(p)
    wrong: list[str] = []
    if len(out.pipes) != MAIN * (BRANCH + 1):
        wrong.append(f"{len(out.pipes)} conduites au lieu de {MAIN * (BRANCH + 1)}")
    dup = naming.duplicates(out)
    if dup:
        wrong.append(f"noms en double {dup[:5]}")
    num = {nid: int(n.name[1:]) for nid, n in out.nodes.items() if n.name[1:].isdigit()}
    if len(num) != len(out.nodes) or any(not n.name.startswith("N") for n in out.nodes.values()):
        wrong.append("noms de nœuds hors N1…")
    res = next(n for n in out.nodes.values() if n.kind == "reservoir")
    if res.name != "N1":
        wrong.append(f"réservoir nommé {res.name}")
    for pipe in out.pipes.values():
        a, b = num.get(pipe.from_node, 0), num.get(pipe.to_node, 0)
        if not (a < b and pipe.name == f"P{b - 1}"):
            wrong.append(
                f"{pipe.name} : {out.nodes[pipe.from_node].name} -> {out.nodes[pipe.to_node].name}"
            )
            break
    if not all(o.name_auto for o in (*out.nodes.values(), *out.pipes.values())):
        wrong.append("nom non automatique")
    renamed = [c for c in out.history[len(p.history) :] if c.field == "name"]
    changed = sum(1 for oid, o in (*out.nodes.items(), *out.pipes.items())
                  if o.name != (p.nodes.get(oid) or p.pipes[oid]).name)  # fmt: skip
    if not changed or len(renamed) != changed:
        wrong.append(f"historique : {len(renamed)} renommages pour {changed} noms changés")
    return "; ".join(wrong) or None


def units_project(typed_as_l_s: bool) -> m.Project:
    """Zone Z1 declares 10 L/s; three junctions inside it take 3, 3 and 4 L/s. Typed in m3/h
    (10.8, 10.8, 14.4 m3/h): converted by `units.to_si`, or (error) read as L/s."""
    p = m.new_project("ref_09 units_explicit (synthétique)")
    x0, y0 = 500000.0, 400000.0
    p, r, _ = m.add_node(p, "reservoir", xy=(x0 - 100.0, y0), props={"head_m": 120.0})
    p, _, _ = m.add_zone(p, polygon_xy=[(x0 - 10, y0 - 10), (x0 + 310, y0 - 10),
                                        (x0 + 310, y0 + 10), (x0 - 10, y0 + 10)],
                         demand_m3_s=units.to_si(10.0, "L/s", "demand_m3_s"))  # fmt: skip
    prev = r
    for i, q_m3_h in enumerate((10.8, 10.8, 14.4)):
        q = q_m3_h / 1000.0 if typed_as_l_s else units.to_si(q_m3_h, "m3/h", "demand_m3_s")
        p, nid, _ = m.add_node(p, "junction", xy=(x0 + 100.0 * i, y0),
                               props={"elevation_m": 80.0, "demand_m3_s": q})  # fmt: skip
        p, _, _ = m.add_pipe(p, prev, nid, de_mm=110, pn_bar=10, material="PE100")
        prev = nid
    return p


def units_explicit() -> str | None:
    """Every input field of the model shows a unit (field table complete, SI unit + display
    unit); a flow typed in m3/h is converted, an unknown unit is refused; values in m3/h read as
    L/s give a units_mismatch failure naming m3/h / L/s (ratio 3.6), the converted ones none."""
    wrong: list[str] = []
    try:
        table = units.field_table()
    except ValueError as exc:
        return str(exc)
    n_fields = sum(len(v) for v in m.NODE_PROPS.values()) + len(m.PIPE_UNITS) + len(m.ZONE_UNITS)
    if len(table) != n_fields or any(not r.si_unit or not r.display_unit for r in table):
        wrong.append(f"{len(table)} champs avec unité sur {n_fields}")
    if not math.isclose(units.to_si(36.0, "m3/h", "demand_m3_s"), 0.01, rel_tol=1e-12):
        wrong.append("36 m3/h != 0.01 m3/s")
    try:
        units.to_si(1.0, "bar", "demand_m3_s")
        wrong.append("unité « bar » acceptée pour une demande")
    except ValueError:
        pass
    bad = [f for f in topology.check(units_project(True)) if f.code == "units_mismatch"]
    good = [f for f in topology.check(units_project(False)) if f.code == "units_mismatch"]
    if (
        len(bad) != 1
        or bad[0].severity != "failure"
        or "m3/h" not in bad[0].message
        or "L/s" not in bad[0].message
        or "3.6" not in bad[0].message
    ):
        wrong.append(f"confusion m3/h / L/s non détectée : {[f.message for f in bad]}")
    if good:
        wrong.append(f"fausse alerte d'unités : {good[0].message}")
    return "; ".join(wrong) or None


# --------------------------------------------------------------------------- #
# Step R4: elevations from a DEM
# --------------------------------------------------------------------------- #

# Synthetic grid in the projected CRS (EPSG 22391): 4 x 3 cells of 100 m, lower-left corner
# (500000, 400000), cell centres x 500050 ... 500350, y 400050 ... 400250. Ground = plane
# z = 100 + 0.01 (x - 500000) + 0.02 (y - 400000): a bilinear read of a plane is exact.
DEM_X0, DEM_Y0, DEM_CELL = 500000.0, 400000.0, 100.0


def _plane(x: float, y: float) -> float:
    return 100.0 + 0.01 * (x - DEM_X0) + 0.02 * (y - DEM_Y0)


def dem_grid_text() -> str:
    nr, nc = 3, 4
    rows = []
    for r in range(nr):  # north row first
        y = DEM_Y0 + DEM_CELL * (nr - 1 - r + 0.5)
        rows.append(" ".join(f"{_plane(DEM_X0 + DEM_CELL * (c + 0.5), y):.4f}" for c in range(nc)))
    head = [f"ncols {nc}", f"nrows {nr}", f"xllcorner {DEM_X0}", f"yllcorner {DEM_Y0}",
            f"cellsize {DEM_CELL}", "NODATA_value -9999"]  # fmt: skip
    return "\n".join([*head, *rows]) + "\n"


def dem_elevation_extraction() -> str | None:
    """A grid dropped as a file (synthetic AAIGrid in a temporary folder) fills the elevation of
    every node inside it (source dem, value = the plane), a pipe vertex too; a node outside the
    grid gets no value and is reported by name; a surveyed node keeps its survey value."""
    p = m.new_project("ref_09 dem_elevation_extraction (synthétique)")
    inside = {(500100.0, 400100.0), (500200.0, 400150.0), (500300.0, 400220.0),
              (500060.0, 400060.0)}  # fmt: skip
    ids: dict[tuple[float, float], str] = {}
    for xy in sorted(inside):
        p, ids[xy], _ = m.add_node(p, "junction", xy=xy)
    p, out_id, _ = m.add_node(p, "junction", xy=(500900.0, 400100.0))
    p, surv, _ = m.add_node(p, "junction", xy=(500150.0, 400200.0))
    a, b = ids[(500100.0, 400100.0)], ids[(500300.0, 400220.0)]
    p, pid, _ = m.add_pipe(p, a, b, vertices_xy=[(500250.0, 400120.0)], de_mm=110, pn_bar=10,
                           material="PE100")  # fmt: skip
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "mnt.asc"
        path.write_text(dem_grid_text(), encoding="ascii")
        grid = elevation.load_local_dem(path)
    res = elevation.assign_elevations(p, dem_grid=grid, survey={surv: 150.0})
    q = res.project
    wrong: list[str] = []
    if grid.crs != "project":
        wrong.append(f"grille lue en {grid.crs}")
    for xy, nid in ids.items():
        z = q.nodes[nid].props.get("elevation_m")
        if z is None or z.source != "dem" or not math.isclose(float(z.value), _plane(*xy),
                                                              rel_tol=1e-9):  # fmt: skip
            wrong.append(f"{q.nodes[nid].name} : {z} au lieu de {_plane(*xy):.3f} (MNT)")
    vz = q.pipes[pid].vertices[1].z
    if vz is None or not math.isclose(float(vz.value), _plane(500250.0, 400120.0), rel_tol=1e-9):
        wrong.append(f"sommet de conduite : {vz}")
    if "elevation_m" in q.nodes[out_id].props:
        wrong.append("nœud hors grille avec une cote")
    name = q.nodes[out_id].name
    if res.outside != [name] or not any(f.code == "outside_dem" and name in f.message
                                        for f in res.findings):  # fmt: skip
        wrong.append(f"nœud hors grille non signalé : {res.outside}")
    zs = q.nodes[surv].props["elevation_m"]
    if zs.source != "survey" or zs.value != 150.0:
        wrong.append(f"levé remplacé : {zs}")
    if not any(f.code == "dem_mismatch" and surv in f.objects for f in res.findings):
        wrong.append("écart levé / MNT (150 m contre 107 m) non signalé")
    return "; ".join(wrong) or None
