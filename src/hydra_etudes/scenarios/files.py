"""Files of the training scenarios (data/scenarios/scenarios.yaml), written from short specs.

Outside the engine: these functions only write DEMO input files (long profiles, EPANET networks,
survey points, Excel bill of prices and values) that the engineer then imports in the Studio.
Deterministic: the same spec gives the same bytes (numpy seed, no clock).
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

DEMO_NOTE = "DEMO – scénario de formation, valeur fictive"
DISCLAIMER = (
    "PROTOTYPE - NOT FOR CONSTRUCTION. Scénario DEMO du pack de formation : lieu réel, valeurs "
    "inventées, à remplacer par le levé et les données réelles."
)


# --------------------------------------------------------------------------- coordinates
def projector(epsg: int):  # noqa: ANN201 - pyproj Transformer
    from pyproj import Transformer

    return Transformer.from_crs(4326, int(epsg), always_xy=True)


def site_xy(site: Mapping[str, float], epsg: int) -> tuple[float, float]:
    """Projected x, y [m] of the scenario site (lon, lat in degrees)."""
    x, y = projector(epsg).transform(float(site["lon"]), float(site["lat"]))
    return round(x, 2), round(y, 2)


# --------------------------------------------------------------------------- long profile
def profile_points(spec: Mapping[str, Any]) -> list[dict[str, float]]:
    """Points of a long profile: TN through the control points (linear) + small DEMO roughness,
    pipe level = TN - depth (+/- a few cm), one point every `spacing_m` (jittered)."""
    rng = np.random.default_rng(int(spec.get("seed", 0)))
    ctrl = np.array(spec["control"], dtype=float)
    length, spacing = float(ctrl[-1, 0]), float(spec["spacing_m"])
    pks = [0.0]
    while pks[-1] + spacing * 1.3 < length:
        pks.append(round(pks[-1] + spacing * float(rng.uniform(0.7, 1.3)), 2))
    pks.append(length)
    ctrl_pk = set(ctrl[:, 0].tolist())
    out = []
    for i, pk in enumerate(pks):
        tn = float(np.interp(pk, ctrl[:, 0], ctrl[:, 1]))
        if pk not in ctrl_pk:
            tn += float(rng.normal(0.0, 0.25))
        depth = float(spec["depth_m"]) + (
            0.0 if i in (0, len(pks) - 1) else float(rng.uniform(-0.05, 0.25))
        )
        out.append(
            {
                "point": i + 1,
                "pk_m": round(pk, 2),
                "tn_m_ngt": round(tn, 2),
                "projet_m_ngt": round(tn - depth, 2),
                "profondeur_m": round(depth, 2),
            }
        )
    return out


def profile_meta(spec: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "generator": "hydra_etudes.scenarios (pack de formation)",
        "disclaimer": DISCLAIMER,
        "source_pdf": "",
        "status": "synthétique",
        "flags": ["profil DEMO du pack de formation : lieu réel, valeurs inventées"],
        "title": spec["title"],
        "plan": spec["name"],
        "from": spec["from"],
        "to": spec["to"],
        "kind": spec.get("kind", "distribution"),
        "usage": spec.get("kind", "distribution"),
        "DE_mm": float(spec["DE_mm"]),
        "PN_bar": float(spec["PN_bar"]),
        "equipment": [],
        "structures": [
            {"name": spec["to"], "label": spec["to"], "pk_approx_m": float(spec["control"][-1][0])}
        ],
    }


def write_profile_csv(spec: Mapping[str, Any], folder: Path) -> list[Path]:
    """<name>.csv (columns of data/demo/DEMO_profil_synthetique.csv) + <name>.meta.json."""
    folder.mkdir(parents=True, exist_ok=True)
    csv_path = folder / f"{spec['name']}.csv"
    cols = ["point", "pk_m", "tn_m_ngt", "projet_m_ngt", "profondeur_m", "source_note"]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for p in profile_points(spec):
            w.writerow(
                [
                    p["point"],
                    f"{p['pk_m']:.2f}",
                    f"{p['tn_m_ngt']:.2f}",
                    f"{p['projet_m_ngt']:.2f}",
                    f"{p['profondeur_m']:.2f}",
                    DEMO_NOTE,
                ]
            )
    meta_path = folder / f"{spec['name']}.meta.json"
    meta_path.write_text(
        json.dumps(profile_meta(spec), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return [csv_path, meta_path]


def write_profile_xlsx(spec: Mapping[str, Any], folder: Path) -> list[Path]:
    """The profile as a surveyor's Excel sheet: a title row, French headers, one row per point."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    folder.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Profil en long"
    ws.append([f"{spec['title']} – {spec['from']} → {spec['to']} (DEMO)"])
    ws["A1"].font = Font(bold=True)
    ws.append(
        ["N° point", "Abscisses", "Altitudes TN", "Altitudes projet", "Profondeur", "Observations"]
    )
    for c in ws[2]:
        c.font = Font(bold=True)
    for p in profile_points(spec):
        ws.append(
            [p["point"], p["pk_m"], p["tn_m_ngt"], p["projet_m_ngt"], p["profondeur_m"], DEMO_NOTE]
        )
    for col, w in zip("ABCDEF", (10, 12, 14, 16, 12, 40), strict=True):
        ws.column_dimensions[col].width = w
    out = folder / f"{spec['name']}.xlsx"
    wb.save(out)
    meta = folder / f"{spec['name']}.meta.json"
    meta.write_text(
        json.dumps(profile_meta(spec), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return [out, meta]


# --------------------------------------------------------------------------- EPANET network
def write_inp(
    net: Mapping[str, Any], site: Mapping[str, float], epsg: int, path: Path, title: str
) -> Path:
    """EPANET 2.2 file (LPS, Hazen-Williams C 140 = PEHD, DEMO) of a branched / looped network.

    Lengths = straight distance x 1.05 (the route follows the streets). Demands in L/s.
    """
    x0, y0 = site_xy(site, epsg)
    res = net["reservoir"]
    xy = {res["id"]: (x0 + res["dx"], y0 + res["dy"])}
    for nid, dx, dy, _z, _q in net["nodes"]:
        xy[nid] = (x0 + dx, y0 + dy)
    L: list[str] = [
        "[TITLE]",
        title,
        "DEMO – pack de formation Hydra : lieu réel, valeurs inventées",
        "",
        "[JUNCTIONS]",
        ";ID  Elev  Demand  Pattern",
    ]
    for nid, _dx, _dy, z, q in net["nodes"]:
        L.append(f" {nid}  {z:.2f}  {q:.3f}  ;")
    # The château is a tank with its real levels when given, else a fixed-head reservoir.
    L += ["", "[RESERVOIRS]", ";ID  Head  Pattern", f" {res['id']}  {res['head']:.2f}  ;"]
    L += ["", "[PIPES]", ";ID  Node1  Node2  Length  Diameter  Roughness  MinorLoss  Status"]
    for pid, a, b, di in net["pipes"]:
        (xa, ya), (xb, yb) = xy[a], xy[b]
        length = math.hypot(xb - xa, yb - ya) * 1.05
        L.append(f" {pid}  {a}  {b}  {length:.1f}  {di:.1f}  140  0  Open  ;")
    L += [
        "",
        "[OPTIONS]",
        " Units  LPS",
        " Headloss  H-W",
        " Trials  40",
        " Accuracy  0.001",
        "",
        "[TIMES]",
        " Duration  0:00",
        "",
        "[REPORT]",
        " Status  No",
        " Summary  No",
        "",
        "[COORDINATES]",
        ";Node  X-Coord  Y-Coord",
    ]
    for nid, (x, y) in xy.items():
        L.append(f" {nid}  {x:.2f}  {y:.2f}")
    L += ["", "[END]", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(L), encoding="utf-8")
    return path


# PEHD PE100 SDR 17 (PN 10): inner diameter [mm] -> outer diameter DE [mm] (EN 12201-2 sizes).
DI_TO_DE = {55.4: 63, 66.0: 75, 79.2: 90, 96.8: 110, 110.2: 125, 141.0: 160, 176.2: 200}


def write_geojson(
    net: Mapping[str, Any],
    site: Mapping[str, float],
    epsg: int,
    path: Path,
    title: str,
    pn_bar: float = 10.0,
) -> Path:
    """The same network as a GIS file (WGS 84 GeoJSON, French field names of network_design.yaml
    `exchange`): nodes with z, demand, head; PEHD pipes with DE and PN (what an .inp lacks)."""
    x0, y0 = site_xy(site, epsg)
    back = projector(epsg)
    res = net["reservoir"]
    pts = {res["id"]: (x0 + res["dx"], y0 + res["dy"])}
    for nid, dx, dy, _z, _q in net["nodes"]:
        pts[nid] = (x0 + dx, y0 + dy)

    def lonlat(nid: str) -> list[float]:
        lon, lat = back.transform(*pts[nid], direction="INVERSE")
        return [round(lon, 8), round(lat, 8)]

    feats: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": lonlat(res["id"])},
            "properties": {
                "id": res["id"],
                "nom": res["id"],
                "type": "reservoir",
                "z_m": res["elevation"],
                "charge_m": res["head"],
            },
        }
    ]
    for nid, _dx, _dy, z, q in net["nodes"]:
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": lonlat(nid)},
                "properties": {
                    "id": nid,
                    "nom": nid,
                    "type": "junction",
                    "z_m": z,
                    "q_m3s": round(q / 1000.0, 6),
                },
            }
        )
    for pid, a, b, di in net["pipes"]:
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [lonlat(a), lonlat(b)]},
                "properties": {
                    "id": pid,
                    "nom": pid,
                    "noeud_am": a,
                    "noeud_av": b,
                    "materiau": "PE100",
                    "de_mm": DI_TO_DE[float(di)],
                    "pn_bar": pn_bar,
                },
            }
        )
    doc = {
        "type": "FeatureCollection",
        "name": title,
        "description": "DEMO – pack de formation Hydra : lieu réel, valeurs inventées",
        "features": feats,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------- survey points
def write_survey(spec: Mapping[str, Any], site: Mapping[str, float], epsg: int, path: Path) -> Path:
    """Survey CSV as a Tunisian surveyor sends it: `;` separator, decimal comma, N;X;Y;Z;Code.

    A grid of nx x ny ground points (code TN) on a plane + DEMO roughness, the 4 corner
    markers (BORNE) and a track along the first row (PISTE)."""
    rng = np.random.default_rng(int(spec.get("seed", 0)))
    x0, y0 = site_xy(site, epsg)
    rows: list[Sequence[Any]] = []
    n = 0
    nx, ny, step = int(spec["nx"]), int(spec["ny"]), float(spec["step_m"])
    for j in range(ny):
        for i in range(nx):
            n += 1
            dx, dy = spec["dx0"] + i * step, spec["dy0"] + j * step
            z = spec["z0"] + spec["slope_x"] * dx + spec["slope_y"] * dy + rng.normal(0, 0.05)
            corner = i in (0, nx - 1) and j in (0, ny - 1)
            code = "BORNE" if corner else ("PISTE" if j == 0 else "TN")
            rows.append((n, x0 + dx, y0 + dy, z, code))

    def fr(v: float, d: int) -> str:
        return f"{v:.{d}f}".replace(".", ",")

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        f.write("N;X;Y;Z;Code\n")
        for n, x, y, z, code in rows:
            f.write(f"{n};{fr(x, 3)};{fr(y, 3)};{fr(z, 3)};{code}\n")
    return path


# --------------------------------------------------------------------------- Excel files
def fill_bpu(template: Path, prices: Mapping[str, float], path: Path) -> Path:
    """The BPU template of the project (prix_xlsx export) with the scenario's market prices."""
    from openpyxl import load_workbook

    wb = load_workbook(template)
    ws = wb.active
    for row in ws.iter_rows(min_row=2):
        code = row[0].value
        if code in prices:
            row[3].value = float(prices[code])
    ws.cell(
        row=ws.max_row + 1,
        column=1,
        value="Prix DEMO du scénario de formation (TND HT) – remplacer par le BPU réel du marché.",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def edit_values(template: Path, changes: Mapping[str, Any], path: Path) -> Path:
    """The values workbook (valeurs_xlsx export) with some values changed, as the engineer would."""
    from openpyxl import load_workbook

    wb = load_workbook(template)
    ws = wb.active
    todo = dict(changes)
    for row in ws.iter_rows(min_row=2):
        key = row[0].value
        if key in todo:
            row[1].value = todo.pop(key)
    for key, value in todo.items():  # new lines: data.<bloc>.<clé>
        ws.append([key, value, "", "", ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
