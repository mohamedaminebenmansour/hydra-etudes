"""M13 — Réseau depuis la carte (spec_M13_reseau_carte). PROTOTYPE, not for construction.

Step R1 (§1), data model (`model`): nodes of every type, pipes with a WGS 84 + projected polyline
(EPSG 22391 / 22332 from config/network_design.yaml), zones, project; every value carries its
source (user / survey / dem / import / demo / calc) and an append-only history; stable ids,
automatic names; JSON file per project that round-trips exactly. Pure functions: each change
returns a new Project. Internal diameter from config/pipes.yaml through m10_reseau.pipes.

Step R2 (§8), imports / exports: `io_inp` (EPANET INP through WNTR, kept EPANET data, round trip),
`io_gis` (KML / KMZ, GeoJSON, Shapefile, GeoPackage, DXF via the M10 importer), `pains` (ref_09
known pains checks).

Step R3 (§2 automatic names, §5 checks): `topology` (checks with fix suggestions, auto-fixes
merge / split / delete recorded in the history), `naming` (renumbering in flow order from the
source, custom prefix per zone), `units` (unit of every input field, L/s vs m3/h mismatch rule).

Step R4 (§3), `elevation`: node and vertex elevations survey > user > DEM > missing (local AAIGrid
or OpenTopography through M11), DEM vs typed check, pipe profiles from the DEM for M10.

Step R5 (§4), `demand`: point, zone, along pipes, from an M11 study; peak / static cases.

Step R6 (§6), `calc`: EPANET via WNTR (+ M11 tree solver when tree), peak / static / 24 h, H-W
exponent 1.852 or another by equivalent C, D-W, PDA, leakage, French alerts, a failed run never
shown as a result; `rebuild`: an M11 study (Chaâmba) rebuilt and calculated as an M13 project.

Step R7 (§7), `design`: economic diameter (smallest DE with J <= J_max, V_min <= V <= V_max, else
explicit failure with the best candidate) iterated with EPANET, pressure-driven upsizing, cost-
optimal option (M12 optimiser machinery), PN from the static envelope, BC / reducer proposals,
M10 per pipe (slopes, cover, ventouses, vidanges, water hammer of rising mains), M11 quantities.

Step R8 (§8), `outputs` + `report`: whole chain on a project file (JSON or any import) -> note APD,
Excel annexes (Chaâmba layout), synoptic DXF, M10 profile DXF per pipe, INP dynamic / static, KML
with result colours, GeoJSON with results, results / trace (CLI `reseau-carte`); `demo_village`:
synthetic DEMO village of data/demo/reseau_carte_demo.json.

Step R9 (§2, §9), `edit` + `studio`: map editor operations (draw with snapping, automatic nodes and
names, split on a pipe, move with lengths recalculated, delete, values typed with their unit),
georeferencing of a scanned plan (affine transform from 2-4 control points); the Studio group
« Réseau depuis la carte » (project held by the server with undo / redo, checks + auto-fix,
elevations, demands, EPANET with 24 h, design, M10 profiles, deliverables, assistant with the
number guard).
"""
