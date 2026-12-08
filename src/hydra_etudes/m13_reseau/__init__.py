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
"""
