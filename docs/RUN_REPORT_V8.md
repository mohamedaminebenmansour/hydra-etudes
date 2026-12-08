# RUN REPORT V8: « Réseau depuis la carte » (M13), draw → check → calculate → design → complete file

**PROTOTYPE – NOT FOR CONSTRUCTION.** Fresh run of 2026-12-08, after the final review (step R10).

> **The demo village is DEMO**: `data/demo/reseau_carte_demo.json` is a **synthetic village** at a fictitious place in EPSG 22391 (no real network, village or survey). Elevations, levels, population, dotation, standpipe flow, pump, prices (config/network_costs.yaml, TND), J max, V min / max, P min / max, cover and PN margin are **DEMO values, « à confirmer »**. Every diameter, cost and verdict below is an **example** of what the engine does, not a conclusion for a real project. Chaâmba (`data/real/chaamba/`) is the only real study used, and it is public in this repository.

## 1. What was built (R1-R9)
Package `src/hydra_etudes/m13_reseau/` (no GPL code copied; EPANET through WNTR; M1, M10, M11, M12 reused, no formula duplicated):
1. **Data model** (R1, `model.py`, config/network_design.yaml): 11 node types (junction, reservoir, tank, source, standpipe, connection, BC, valve, pump, air valve, drain), pipes as polylines in WGS 84 + EPSG 22391 / 22332 (pyproj, `m10_reseau.geo.from_wgs84`), zones, project rules; every value `Sourced` (user / survey / dem / import / demo / calc), append-only history, stable ids `node-1` / `pipe-1` and names `N1` / `P1`; JSON save / load exact; Di from config/pipes.yaml through `m10_reseau.pipes`.
2. **Imports / exports** (R2, `io_inp.py`, `io_gis.py`): EPANET INP (WNTR, coordinates, valves / pumps as in-line device nodes, the rest of the INP kept), KML / KMZ, GeoJSON, Shapefile (pyshp), GeoPackage (sqlite3 + own WKB reader / writer), DXF (M10 importer) and DXF synoptic.
3. **Topology checks and automatic names** (R3, `topology.py`, `naming.py`, `units.py`): 16 checks (spec §5) each a traced check `M13.TOPO.<code>.<ids>` with a French message naming the objects, the location and a fix; auto-fix merge / split / delete recorded in the history; renumbering in flow order from the source, zone prefixes; unit of every field and the L/s vs m³/h rule.
4. **Elevations** (R4, `elevation.py`): survey > user / import > DEM > interpolated > DEMO (ranks in config, a lower source never replaces a higher one); local AAIGrid in `data/dem/` or OpenTopography after a click (key from the environment, never written); pipe profiles every 10 m → M10 profile « profil issu du MNT – à remplacer par le levé »; DEM vs typed check.
5. **Demand** (R5, `demand.py`): point demands (standpipe, connection, potence), zones (population × dotation through M11, split by half connected length or equally), distributed along pipes (débit en route, source share to the other end), from an M11 study; peak and static cases; every allocation a step `M13.DEM.*`.
6. **Calculation** (R6, `calc.py`, `rebuild.py`): EPANET peak / static / 24 h; Hazen-Williams 1.852 or legacy 1.85 (through an equivalent C per pipe), Darcy option, PDA option, leakage option; M11 tree solver cross-check on trees; French alerts (non-convergence with the iterations, negative pressure with node and value, status changes, disconnections); a failed run is marked invalid and shows no value.
7. **Automatic design** (R7, `design.py`): economic DN (smallest DN with J ≤ J max and V min ≤ V ≤ V max) iterated with EPANET until stable, upsizing for low pressure, cost-optimal option with the M12 optimiser machinery (shown, not adopted), PN per pipe from the static envelope, BC / pressure-reducer proposals with chainage, x, y, level, profiles per pipe → M10 (ventouses, vidanges, slope blocks, cover, water hammer on rising mains), quantities and cost through M11; every choice a `M13.DESIGN.*` step with its French reason.
8. **Outputs and CLI** (R8, `outputs.py`, `report.py`, `demo_village.py`, config/reseau_carte_outputs.yaml): `python -m hydra_etudes reseau-carte <project.json | file.kml | file.inp | …>` → `outputs/reseau-carte-<name>/`: note_APD.docx, annexes.xlsx, synoptique.dxf (georeferenced), profils/<pipe>.dxf (M10), reseau_dynamique.inp, reseau_statique.inp, reseau.kml (result colours), reseau.geojson, results.json, trace.json.
9. **Studio group « Réseau depuis la carte »** (R9, `edit.py`, `studio.py`, api.py `/api/carte/*`, studio/js `viz/netedit.js`, `views/rcviews.js`, `views/rcstudy.js`): 10 views Carte (editor: draw, snap, automatic nodes / names, move, split, delete, undo / redo, scanned plan with 2-4 control points), Contrôles, Altitudes, Demandes, Calcul (colours + 24 h slider), Dimensionnement, Profils, Équipements & PN, Quantités & coût, Livrables; Assistant panel (rules texts without a click, model on click through the M12 NUMBER GUARD, provider · model shown, fixes only as clickable actions); Présentation +5 scenes / 60 s; README « Simple install » (5 lines).

Tests: tests/test_m13_{model,io,topology,elevation,demand,calc,design,outputs,studio}.py (164 tests).

## 2. ref_09 (tests/reference/ref_09_reseau_carte.yaml), item by item
Validator: **ref_09 27 / 27 green (100 %), PENDING_REFS emptied in this step**; ref_01 to ref_08 unchanged.

| Block | Item | Expected | Engine | Result |
|---|---|---|---|---|
| distributed_demand | unit_flow_l_s_per_m | 0.01 | 0.01 | green |
| | demand_B_l_s | 2.0 | 2.0 (source share of A moved to B) | green |
| | demand_C_l_s | 2.5 | 2.5 | green |
| | demand_D_l_s | 1.5 | 1.5 | green |
| | total_l_s | 6.0 | 6.0 | green |
| economic_diameter | J max 12, V max 1.5 | Di 90 | 90 (J 10.21 m/km, V 0.79 m/s; Di 74 gave J 26.48 > 12) | green |
| | J max 30, V max 1.5 | Di 74 | 74 (J 26.48 m/km, V 1.16 m/s; Di 64 gave J 53.69 > 30 and V 1.55 > 1.5) | green |
| | J max 60, V max 1.5 | Di 74 | 74 (Di 64 rejected: V 1.55 > 1.5) | green |
| | J max 5 | none | none + best candidate Di 90 (J 10.21 > 5), « à décider par l'ingénieur » | green |
| chaamba_round_trip | pressures_vs_ref_07_m | ≤ 0.15 m | **0.101 m** (node 29, peak, 27.759 vs 27.86 m) | green |
| | lengths_kept | study lengths override, flagged | every pipe at the study length, flagged; 3 longer on the plan | green |
| inp_round_trip | same_results | heads ≤ 0.01 m, ids kept | Net1 (11 nodes / 13 links) and Net3 (97 / 119): max 0 m, ids kept | green |
| | coordinates_kept | yes | x, y max 0 m on both | green |
| topology_checks | disconnected_component_found | 1 failure naming the nodes | island of 2 junctions → 1 failure naming both | green |
| | dangling_end_found | warning + auto-fix merge | end 0.4 m from a node (snap 0.5 m) → warning, merge → clean | green |
| | duplicate_nodes_found | failure | junction 5 mm from another (tolerance 0.01 m) → failure | green |
| | zero_length_pipe_found | failure | pipe between two nodes at the same point → failure | green |
| | missing_elevation_found | failure | junction without elevation → failure naming it | green |
| | clean_network_passes | no failure | reservoir + 3 junctions, 1 loop → no failure / warning, info « 1 boucle » | green |
| known_pains | auto_naming_500_pipes | 500 pipes named in flow order | N1 = reservoir, Pk feeds N(k+1), no duplicate, history of each renaming | green |
| | dem_elevation_extraction | every node from a test grid, outside reported | 4 nodes + 1 vertex filled (source dem), 1 node outside reported by name, survey kept, DEM gap flagged | green |
| | valve_properties_in_inp | PRV setting / diameter / type unchanged | PRV / PSV / PBV / FCV / TCV through INP → model → INP | green |
| | units_explicit | unit on every field; L/s vs m³/h detected | SI + display unit on every field; m³/h typed as L/s → units_mismatch (ratio 3.6) | green |
| | reuse_existing_data | shapefile / KML → model | Shapefile 3 pipes (DN / PN / MATERIAU) + KML 2 paths → pipes 500 / 300 / 400 / 500 / 500 m | green |
| | negative_pressure_flagged | node and value | P = −9.15 m kept in the results, French alert with node and value, P_NEG check failed, KML colour « négative » | green |
| | non_convergence_reported | French warning, result invalid | 1 trial allowed → French alert (iterations, flow change), invalid, no values, CONV check failed; converges with 40 | green |
| | simple_install | pip install + studio | README « Simple install » 5 lines, pyproject without QGIS / PostGIS / GDAL, `studio` command | green |

## 3. Chaâmba rebuilt through M13 vs ref_07
`m13_reseau.rebuild` reads `data/real/chaamba` (pipes.csv, nodes.csv; no nodes_xy.csv → synthetic plan), builds the M13 project, exports it to EPANET and runs each study case with exponent 1.85 (equivalent C per pipe).
- **Max pressure difference vs the study: 0.101 m** (re-measured in this run: 0.1014 m, node 29, peak, 27.759 vs 27.86 m; limit 0.15 m). Same value as R6.
- EPANET (equivalent C) vs the M11 tree solver: 5.8e-5 m (peak), 5.7e-5 m (static).
- Lengths: every pipe calculated at the study length (`length_study_m`, flagged); 3 pipes are longer on the synthetic plan.
- The M11 study itself is unchanged: `etude-aep data/real/chaamba/project.yaml` exit 0, 1639 steps, **13 of 127 checks not satisfied** (as in V6 / V7), comparison 283 values: 260 OK, 4 APPROX, 6 INCONSISTENT, 9 NON REPRODUIT, 4 À DÉCIDER.

## 4. Demo village result (`reseau-carte data/demo/reseau_carte_demo.json`)
25 nodes (16 junctions, 1 borehole F1 with its surface bâche, 1 pump SP1, 1 elevated tank R1, 6 standpipes BF1-BF6), 30 pipes, **6 803 m**; zone Z1 1 500 inhabitants; topology: 0 failure, 0 warning, 1 info (6 independent loops). Run time 5.0 s, 1981 steps, 265 checks.

| | Before (drawn) | After (automatic design) |
|---|---|---|
| DE | 63 × 25, 90 × 5 | **63 × 23, 75 × 2, 110 × 2, 125 × 3** (7 upsized, 0 reduced) |
| PN | 16 × 3 (rising main), 10 × 27 | **PN 10 × 30** (3 changed: static envelope ≤ 1000 kPa) |
| Pressure at peak | – | 18.49 m (T1) to 62.44 m (H2) |
| Static pressure | – | 20.50 m to 71.50 m (H2) |

- **Diameter changes** (each a `M13.DESIGN.*` step with its reason): P1, P2, P3 (borehole → rising main → R1) DE 90 → 125 (« DE 125 retenu (J = 7,13 m/km, V = 0,88 m/s) : DE 110 donnait J = 13,25 m/km > 10 m/km »); P4, P5 (trunk main R1 → T1 → G11) DE 90 → 110; P6, P15 (street grid) DE 63 → 75. Diameters stable after 3 EPANET passes.
- **Cost-optimal option** (M12 machinery on P4 and P5, 4 compliant options): the design itself is rank 1 (175 876 TND for the pipes); the others cost 178 067 to 180 266 TND with more pressure margin. Shown, not adopted.
- **PN**: all PN 10; highest static envelope P2 (rising main) 80.10 m = 786 kPa ≤ 1000 kPa. Water hammer on the rising main P2: PN 10 VÉRIFIÉ (P_stat + ΔH = 10.07 bar, limit 12.50 bar).
- **Equipment**: 2 ventouses (P3, P23), 1 vidange (P3), 3 chambers. **Protections**: 2 pressure reducers (RED_SERVICE) proposed upstream of P23 (static 71.50 m > 60 m at H2) and of P29 (60.50 m > 60 m at BF5), at x 514900, y 317940.
- **Cost DEMO: 180 876 TND** = pipes and trench 175 876 + equipment 5 000 (prix DEMO, à confirmer).
- **Cases**: peak, static and 24 h valid (EPANET converged).
- **5 checks not satisfied (results, not errors)**:
  1. `M13.DESIGN.P3.M10.WH.P3.check_cavitation`: water hammer on the rising main P3 with the **DEMO instantaneous closure**: P_dyn − ΔH = −15.33 m < −7.61 m (cavitation possible). A real closure time (`T_ferm_s`) or an anti-surge device is needed (as M10).
  2. to 5. `M13.DESIGN.CHK.P_MAX.H1`, `.H2`, `.BF5`, `.BF6`: static pressure 64.5 / 71.5 / 60.5 / 65.0 m > p_max 60 m (DEMO) in the hamlet down the valley. The two reducers are **proposed but not put in the recalculation** (the engineer places them; R7 / R8 open point).

**Independent recomputation** (numpy / yaml / openpyxl script in the scratchpad, no engine import; reads the delivered files only to compare):

| Value | Recomputed | Engine | |
|---|---|---|---|
| zone Z1 flow 1500 × 50 / 1000 × 1.15 × 1.25 / 86400 | 1.24783 L/s | 1.24783 L/s | equal |
| Σ half lengths of the zone nodes W | 3 912.60 m | 3 912.60 m | equal (BF1 lies exactly on the zone edge: counted inside, as the engine rule says) |
| demand of G12 = Q × w / W | 0.0892993 L/s | 0.0892993 L/s | equal |
| total network demand at peak (zone + 6 × 0.5 + 2 × 0.3) | 4.84783 L/s | 4.84783 L/s | equal |
| HW head loss P2 (DE 125, Di 110.2 mm, L 775.5 m, Q 7.449 L/s, C 150, 10.667 L Q^1.852 / (C^1.852 D^4.871)) | 4.0943 m | 4.0942 m (EPANET) | +0.003 % |
| HW head loss P3 / P4 / P5 | 4.6210 / 2.0103 / 2.0039 m | 4.6209 / 2.0102 / 2.0038 m | +0.003 % |
| PN of P2 (80.10 m × 9.81 = 786 kPa ≤ 1000 kPa) | PN 10 | PN 10 | equal |
| length, mass +5 %, excavation of the 4 DE classes | – | – | equal (0.0000 %) |
| cost Σ q × p (config prices × recomputed quantities + 2 × 900 + 1 × 1100 + 3 × 700) | 180 875.51 TND | 180 875.51 TND | equal |
| Σ quantity × unit price of the 23 rows of annexes.xlsx « Quantités et coût » | 180 875.5051 TND | 180 875.5051 TND (MONTANT TOTAL DEMO) | equal (0.0) |

## 5. Speed on a 500-pipe synthetic network (`pains.network_500`: 501 nodes, tree, 100 main pipes + 4-pipe branches)
Measured alone (script in the scratchpad, nothing else running), 12 logical cores; building the synthetic project itself takes 2.1 s (not counted).

| Operation | Time | Spec §10 target | |
|---|---|---|---|
| topology checks (16 checks, 1 info « boucles ») | **0.074 s** | < 1 s | met |
| automatic names (renumber 1001 objects) | **0.016 s** | (< 1 s, R3 test) | met |
| DEM: elevations of 501 nodes from a local grid | **0.13 s** | cached / fast | met (grid read memoised) |
| DEM: 500 pipe profiles every 10 m | **0.19 s** (0.21 s the second time) | cached / fast | met |
| EPANET steady (peak, + M11 tree cross-check) | **0.50 s** | < 2 s | met |
| diameter design (economic DN + EPANET loop + pressure upsizing) | **4.9 s** (converged, pressures OK) | < 30 s | met |
| full `design.design` without the optimiser (DN, PN, 500 M10 profiles, quantities) | 12.2 s | – | – |
| full `design.design` with the optimiser (default) | 46.9 s | – | – |
| final calculation peak + static + 24 h | 1.1 s | – | – |
| **whole `reseau-carte` chain + every file** (500 profile DXFs, note with 29 589 steps, workbook, trace) | **101.8 s** | – | about half is writing the files |

500-pipe result (DEMO rules, all pipes drawn DE 110): 87 upsized, 407 reduced, 4 510 checks, peak pressure 10.1-22.0 m, cost 627 354 TND DEMO. Timing tests (`-m timing`, run without `-n`): checks 0.08 s, DEM 2.3 s (test incl. grid build), steady 2.40 s wall for the test call (run_case itself < 2 s asserted), design 7.3 s: all pass.

## 6. Tests and timings
1223 tests (164 in tests/test_m13_*), markers `slow` (116 tests) and `timing` (11 tests, wall-clock limits, run without xdist). 12 logical cores.

| Run | Before xdist (V8 test-speed step, 1057 tests) | R10 (1223 tests) |
|---|---|---|
| full suite serial | 1057 passed in 265 s (V7 N10 with a cold optimiser cache: 48 min) | 1212 passed in 327.4 s (+ timing 33.4 s): xdist 2.2 times faster |
| full suite parallel `-n auto -m "not timing"` | – (introduced: 1050 passed in 174 s) | **1212 passed in 148.7 s** |
| timing `-m timing` (serial) | 7 passed in 19 s | **11 passed in 33.4 s** |
| fast check `-n auto -m "not slow and not timing"` | – (introduced: 934 passed in 75 s) | **1096 passed in 93.5 s** |

The full suite was not long this time (148.7 s) although the CLI `nouveau-reservoir` cache was cold (232.3 s, see § 10). The Studio server-start tests (20 s wait) passed in the full parallel run: no change was needed (they stay an open point under heavy load, § 8).

## 7. What the engineer must confirm (open points R1-R9)
1. **DEMO design rules** (config/network_design.yaml `design`, `design_auto`): J max 10 m/km, V 0.30-1.50 m/s, P min 100 kPa, p_max 600 kPa (static), PN margin 0, cover 0.80 m, DE catalogue, upsizing limit; V < V min is a remark only (as the tank demo).
2. **Demand** (R5): dotation 50 L/hab/d, losses 15 %, Kj 1.25, standpipe 0.5 L/s, connection 0.05 L/s, potence 2.0 L/s; no hourly peak coefficient (M11 has the peak day only); the 24 h pattern is a DEMO rural pattern.
3. **Water hammer** (R7, R8): closure DEMO = instantaneous → cavitation fails on rising mains (demo P3), as in M10; real closure time and protection to decide.
4. **Pressure reducers / BC** (R7): proposed with location and level, not modelled in the recalculation; reducer setting = lowest served level + p_max, to check with the peak pressures.
5. **Elevations** (R4): DEM 30 m = screening only; priority ranks and 10 m DEM-vs-typed threshold DEMO; M10 level reference = pipe axis (D/2 not subtracted); GeoTIFF reader untested (tifffile absent); KML re-import loses vertex elevations.
6. **Calculation options** (R6): 24 h runs EPANET at 1.852 (equivalent C only for the steady cases); PDA 0 / 100 kPa, leakage 2e-5, pump restart 0.5 m, check-valve pipe 1 m: DEMO; source level = absolute; minor losses folded into the equivalent C; M10 per-pipe checks with 0 % singular losses (to match EPANET).
7. **Topology** (R3): severities of missing_de_pn (warning) and missing_elevation (failure), snap 0.5 m / 10 px, units check only for zones with a declared demand.
8. **Outputs** (R8, R9): profile DXFs drawn with M10 settings (Colebrook) while the M13 checks are Hazen-Williams (said in the note); DXF checked by ezdxf only (not AutoCAD); the cost-optimal option is shown, never adopted automatically; prices DEMO (network_costs.yaml).
9. **Libraries** (owner): pyshp and pyproj are used but not yet in the CLAUDE.md allowed list.

## 8. Honest limits (NEXT_STEPS_V8 §6)
- Elevations from the free terrain model (30 m) are for a preliminary study only; an execution file needs a real survey (the PLs).
- Prices, dotations, pressure limits, J max, standpipe flow are DEMO until confirmed by an engineer / a real price list.
- The pressure-driven and leakage options are for « what if » studies; the default stays the classic method of Tunisian studies (demand-driven, Hazen-Williams).
- Seen in the browser at R9 (headless Edge): the 10 views with engine values. Not clicked in a browser: the 24 h slider, drawing clicks, plan calibration, tiles (tested through the API only). The Studio server-start tests wait up to 20 s and were seen to time out at R8 / R9 when the PC was overloaded; green in this run (§ 6).

## 9. How to run (PowerShell, in the project folder)
```
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m hydra_etudes reseau-carte data/demo/reseau_carte_demo.json
.venv\Scripts\python.exe -m hydra_etudes studio
.venv\Scripts\python.exe -m hydra_etudes validate
```
- `reseau-carte` accepts a project JSON, a KML / KMZ, GeoJSON, Shapefile, GeoPackage, DXF or EPANET INP file and writes `outputs\reseau-carte-<name>\` (about 5 s for the demo village). Exit 0 = ran (failed checks are results), 1 = unreadable input or chain stopped (blocking topology), 2 = file missing.
- In the Studio → **Réseau depuis la carte**:
  1. **Carte**: click « Afficher la carte », then draw a pipe (click points, double-click to finish). Nodes appear and are named by themselves.
  2. **Contrôles**: the list of problems; click one to zoom on it, then « Corriger ».
  3. **Calcul**: pressures in colour on the map; move the hour slider.
  4. **Dimensionnement**: the diameters chosen and why; **Livrables**: download the Word, Excel, DXF, EPANET and Google Earth files.
- Your own network: export a path from Google Earth as KML (right-click → Enregistrer le lieu sous → .kml) and import it.
- Tests: fast check `.venv\Scripts\python.exe -m pytest -n auto -q -m "not slow and not timing"`, full `-m "not timing"` with `-n auto`, then `.venv\Scripts\python.exe -m pytest -q -m timing` without `-n`.

## 10. Final review (R10)
**Run of everything (2026-12-08)**:
- pytest: full parallel **1212 passed (148.7 s)** + timing **11 passed (33.4 s)** = 1223, 0 failed, 0 skipped.
- `validate`: **Overall PASS (0 exact RED)**; ref_01 100 % (19 OK), ref_02 100 % (17 OK, 1 INCONS, 1 not impl.), ref_03 100 % (10), ref_04 100 % (4), ref_05 100 % (33 OK, 5 info), ref_06 100 % (12), ref_07 99 % (225 OK, 3 grey owner, 1 info), ref_08 100 % (12 OK, 1 not impl. = the info note), **ref_09 100 % (27 OK)**. ref_01-08 unchanged vs the PHASE 0 line.
- `demo`: 1147 steps, 119 checks, 0 fail, raft 8.45 m (unchanged).
- `reseau-carte data/demo/reseau_carte_demo.json`: exit 0, 5.0 s, unchanged since R8 (§ 4).
- `etude-aep data/real/chaamba/project.yaml`: exit 0, 1.8 s, 13 of 127 checks not satisfied (unchanged).
- `nouveau-reservoir data/demo/nouveau_reservoir.yaml`: exit 0, **232.3 s cold** (cache invalidated by the V8 source files; 256 computed, 0 from cache), results unchanged: 256 variants, 154 compliant, best 6 columns 117 537 / 171 243 TND, demo design 160 628 / 220 600 TND, −22.4 %; shaft 4.07 /s, columns 0.33 /s.
- Studio API on an own server (port 8797, stopped after; no other process touched): POST /api/carte/demo 200 (0.38 s), GET /api/carte 200, /checks 200, /calc 200 (0.74 s), /design 200 (117 Ko, 1.90 s), /outputs 200, /api/assistant/status 200, / 200.

**Defects found**: none in the engine. tests/test_references.py: `PENDING_REFS = set()` (« V8: emptied in step R10 (every ref_09 item has its adapter) »): stricter, ref_09 must now be fully green, and it is.

**Recomputed outside the engine**: § 4 (demand, Hazen-Williams head loss, velocity, PN, quantities, cost): all equal (largest difference 0.003 %, the float32 rounding of EPANET). One reading point found and explained, not a defect: BF1 lies exactly on the edge of zone Z1 and the engine rule « un point sur un bord est dedans » counts it in the zone (a hand calculation that excludes edge points gets W 3 882.6 m instead of 3 912.6 m).

Also reviewed, nothing to fix: privacy (git tracks nothing new from `data/real`, no PDF, no key; the report holds only synthetic demo values and the public Chaâmba study), PROTOTYPE label in every output file, French outputs.
