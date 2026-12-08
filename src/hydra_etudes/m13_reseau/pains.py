"""Known pains of other tools (QWater / Giswater / EPANET users) turned into checks (ref_09
`known_pains_of_other_tools`). Each function builds its own small synthetic files in a temporary
folder (no private data) and returns None when the pain cannot happen in Hydra, else the reason.

Step R2: valve_properties_in_inp, reuse_existing_data. The other pains come with later steps.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

from hydra_etudes.m13_reseau import io_gis, io_inp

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

