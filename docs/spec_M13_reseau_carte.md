# spec_M13: "Réseau depuis la carte": draw → check → calculate → design → complete file

Goal: the engineer draws a drinking-water network on a map (or imports it), and the app automatically builds the model, checks it, calculates it with EPANET, designs it (diameters, PN, equipment, profiles, water hammer, quantities) and produces the complete APD-style file. One simple app: no QGIS, no PostgreSQL to install.
Learned from EPANET, QWater, Giswater, QGIS (features and user complaints, see docs/V8_IDEE_4_APPLICATIONS.md). No GPL code copied: our own implementation. EPANET/WNTR used directly. Reuse M1, M10 (profiles, equipment, PN, water hammer), M11 (demand, reservoir behaviour, pumping, network solver, note/annex writers), M12 (optimiser, assistant, number guard). Never duplicate a formula.

## 1. Network data model (`m13_reseau/model.py`, JSON file per project)
Objects with stable ids, properties, source of each value (user / survey / DEM / import / DEMO) and history:
- Nodes: junction, reservoir (fixed head), tank (levels, diameter or volume curve), source (borehole: levels, yield), standpipe (borne fontaine), connection, BC (break-pressure tank), valve (PRV/PSV/FCV/TCV/isolation/check), pump (curve or power), air valve, drain.
- Pipes: polyline geometry (WGS84 + projected EPSG 22391/22332), material, DE, PN, internal diameter (from config/pipes.yaml), roughness, length (geometric, editable), status.
- Zones: polygons with population / demand (hydraulic zones).
- Project: CRS, units, design rules (config/network_design.yaml, DEMO values with comments).

## 2. Drawing on the map (Studio, Leaflet + OSM/satellite, consent click as today)
- Tools: draw pipe (polyline, click to add vertices, double click to finish), place node objects, move, split pipe at a point, delete, undo/redo.
- **Snapping** to existing nodes and pipe ends (tolerance in pixels and metres, config).
- **Automatic nodes**: a node is created at each pipe end; a pipe ending on another pipe splits it and creates a junction (option).
- **Automatic names**: N1… / P1… numbered in flow order from the source (renumber button), custom prefixes per zone; names never typed by hand (QWater users' main complaint).
- Live labels: name, DE/PN, length, elevation, pressure after calculation.
- Background: OSM, satellite (Esri, view only), georeferenced scanned plan (image + 2–4 control points, affine transform).

## 3. Elevations
Priority per node and per pipe vertex: survey (profile CSV / DXF from M10) > user > DEM > missing.
- DEM: Copernicus GLO-30 via OpenTopography (key from env, cache) or a local GeoTIFF/ASCII grid the user drops in data/dem/ (read without GDAL: AAIGrid; GeoTIFF via tifffile if installed, else ask to convert).
- **Pipe profile from DEM**: sample every X m (config, e.g. 10 m) along each pipe → ground line → pipe line = ground − cover (config) → feeds M10 (slopes, ventouses, vidanges, PN, water hammer) per pipe. Labelled "profil issu du MNT – à remplacer par le levé" (30 m DEM is a screening tool, not a survey).
- Check: nodes with DEM vs typed elevation difference > threshold → warning.

## 4. Demand allocation (each method a CalcStep)
1. Point demands (standpipes 0.5 L/s DEMO, connections, potences).
2. Zones: population × dotation (M11 demand) split to the nodes inside the polygon (equal or by length).
3. **Distributed along pipes ("débit en route")**: unit flow q = Q_total / ΣL; each pipe gives q × L / 2 to each end; the share of a source/reservoir end is given to the other end (so ΣD = Q_total).
4. From an M11 study (project.yaml).
Peak coefficients and static case (coefficient 0.01) as in M11.

## 5. Topology and data checks (before any calculation, Giswater-like, each = check with a fix suggestion)
Disconnected components (each must reach a source/reservoir), isolated nodes, duplicate nodes within tolerance, overlapping or duplicate pipes, zero/very short pipes, dangling ends close to another node (not snapped), pipe crossing without node (warning only), missing elevation, missing DE/PN, elevation jump > threshold between consecutive vertices, demand at a reservoir, units mismatch (L/s vs m³/h), loop count (info). **Auto-fix buttons** for snap / merge / split; every fix recorded.

## 6. Calculation (EPANET via WNTR + own tree solver when the network is a tree)
- Cases: dynamic (peak), static (coef 0.01), 24 h extended period with tanks and pumps (M11 behaviour for the reservoir).
- Options: Hazen-Williams (exponent 1.852 default, 1.85 legacy) / Darcy-Weisbach (Colebrook); demand-driven (default) and **pressure-driven** (EPANET 2.2 PDA) as an option; leakage emitter option (DEMO coefficient).
- **Clear warnings in French** (EPANET's weak point): non-convergence (with the iteration info), negative pressure (where and how much), disconnected during simulation, valve/pump status changes, unbalanced. Never present a failed simulation as a result.

## 7. Automatic design
1. **Diameters (economic, QWater-style but justified)**: for each pipe, smallest DN of the catalogue with J ≤ J_max and V_min ≤ V ≤ V_max (config); iterate with EPANET until diameters are stable (max N iterations); then check node pressures (min service, max static) and adjust upstream pipes if needed.
2. **Cost-optimal option**: reuse the M12 optimiser on DN choices with pipe costs (config/network_costs.yaml), keep only compliant designs, rank by cost.
3. **PN per pipe** from the static envelope (rule in config, e.g. > 100 m → PN16), **BC / pressure reducer** proposal where static pressure exceeds the highest PN, with location and level.
4. **Profiles per pipe** (survey or DEM) → M10: ventouses, vidanges, slope blocks, cover, water hammer for rising mains.
5. Quantities and cost (lengths per DE/PN +5 %, trench, equipment, chambers) → M10/M11 writers.
Every automatic choice = CalcStep with the reason ("DE 110 retenu : DE 90 donnait J = 12,4 m/km > 10").

## 8. Imports / exports
Import: KML/KMZ (Google Earth paths and placemarks), GeoJSON, Shapefile (pyshp, pure Python), GeoPackage (sqlite3 + WKB via shapely), DXF (existing M10 importer), EPANET INP (WNTR reader, with coordinates). Export: INP (dynamic and static), KML with results colours, GeoJSON, DXF synoptic georeferenced, Excel annexes (Chaâmba layout), Word APD note, per-pipe profile DXF (M10).
Round trips must keep ids, geometry (≤ 1 cm), properties and results.

## 9. Studio group "Réseau depuis la carte"
Views: Carte (editor), Contrôles (topology list with zoom + fix), Altitudes (DEM / survey, profiles), Demandes (method, map of demands), Calcul (pressures/velocities on the map, time slider for 24 h, static/dynamic toggle), Dimensionnement (iterations of diameters, before/after, cost), Profils (per pipe, M10 view reused), Équipements & PN, Quantités & coût, Livrables, Assistant panel (free AI: explains checks and warnings, proposes fixes as actions the user clicks; number guard). Presentation chapter 60 s.

## 10. Performance
500 pipes: checks < 1 s, EPANET steady < 2 s, diameter design < 30 s, DEM sampling cached.
