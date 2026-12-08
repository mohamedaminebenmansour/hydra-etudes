# NEXT STEPS V8: "Réseau depuis la carte" (draw → check → calculate → design → complete file)

## What you get at the end
In the Studio you **draw the network on the map** (or import it from Google Earth, a shapefile, a DXF or an EPANET file). The app:
1. creates and names the nodes automatically, takes the elevations from the terrain model or your survey,
2. checks the network (disconnected pipes, unsnapped ends, duplicates, missing elevations…) and proposes fixes,
3. calculates it with EPANET (peak, static, 24 h) with clear French warnings,
4. **designs it**: diameters, PN, break-pressure tanks, ventouses and vidanges, profiles, water hammer, quantities and cost,
5. produces the full file: Word note, Excel annexes, DXF synoptic and profiles, EPANET file, Google Earth file.
It is tested against the real Chaâmba study and against the known problems of QWater, Giswater and EPANET.

---

## 1. Before you start (5 min, beginner steps)
1. Unzip `hydra-pack-v8.zip` (right-click → Extract All).
2. Rename the extracted folder to `_pack_v8` and move it **inside** `hydra-etudes` → `hydra-etudes\_pack_v8\`.
3. Free AI for the assistant: keep Ollama open (llama icon running). Better quality (optional, if 16 GB RAM): in PowerShell `ollama pull gemma4:12b`.
4. Elevations (optional): if you created a free OpenTopography key, it is already in `OPENTOPOGRAPHY_API_KEY`. Without it, the app asks you to type elevations or drop a terrain file in `data\dem\`.

## 2. Start the automatic run
1. VS Code in `hydra-etudes` → terminal → `claude`.
2. `/model` → **Sonnet**.
3. **Shift+Tab** until "auto-accept edits".
4. Paste the prompt of section 3 once. Answer "Yes, and don't ask again" for pytest / python / git / pip.
5. If it stops (limit): wait, new session, paste the prompt of section 4.

## 3. Orchestrator prompt (paste once)
```
You are the orchestrator for pack V8 "Réseau depuis la carte". Work automatically, step by step, without waiting for me.

PHASE 0 SETUP: copy _pack_v8/docs/* -> docs/ ; _pack_v8/tests/reference/ref_09_reseau_carte.yaml -> tests/reference/ ; _pack_v8/NEXT_STEPS_V8.md -> docs/. Add "_pack_v8/" to .gitignore. Check privacy rules (data/real/* private except chaamba). Check Ollama (GET http://localhost:11434/api/tags): keep the model rule of config/ai.yaml (first installed of models_preference, never *-coder, never :cloud); record the model in RUN_LOG. Run pytest (green), commit "V8 setup", push.

Then execute these steps, each in its own sub-agent, never two in parallel. Give each sub-agent only its step text + "Read CLAUDE.md, docs/PROGRESS.md, docs/spec_M13_reseau_carte.md (only the sections named) and docs/V8_IDEE_4_APPLICATIONS.md if useful". Reuse M1, M10, M11, M12 (never duplicate a formula). No GPL code copied from QWater/Giswater/QGIS.
STEP R1 Data model (spec §1): package m13_reseau, model.py (nodes of all types, pipes with geometry WGS84 + projected EPSG 22391/22332 via pyproj, zones, sources of values, history), JSON save/load, config/network_design.yaml (DEMO). Tests.
STEP R2 Imports/exports (spec §8): INP (WNTR, coordinates), KML/KMZ, GeoJSON, Shapefile (pyshp), GeoPackage (sqlite3 + shapely WKB), DXF (reuse M10 importer). Adapter ref_09 inp_round_trip (Net1, Net3) and known_pains valve_properties_in_inp, reuse_existing_data. Tests with small synthetic files created in tests (no private data).
STEP R3 Topology checks + auto names (spec §2 naming, §5): checks with fix suggestions and auto-fix (snap/merge/split), renumbering in flow order from the source, custom prefixes. Adapters ref_09 topology_checks and known_pains auto_naming_500_pipes, units_explicit.
STEP R4 Elevations (spec §3): priority survey > user > DEM; DEM from OpenTopography (key from env, cache) or local AAIGrid in data/dem/; pipe profiles sampled every X m; DEM vs typed check. Adapter known_pains dem_elevation_extraction (test grid). Never print a key.
STEP R5 Demand (spec §4): point, zones, distributed along pipes (source share to the other end), from M11 study; peak and static cases. Adapter ref_09 distributed_demand.
STEP R6 Calculation (spec §6): EPANET via WNTR (+ M11 tree solver when tree), dynamic / static / 24 h, HW 1.852 or 1.85, Darcy option, PDA option, leakage option (DEMO), French warnings (non-convergence, negative pressure with node and value, status changes); a failed simulation is never shown as a result. Adapters ref_09 chaamba_round_trip, known_pains negative_pressure_flagged, non_convergence_reported.
STEP R7 Automatic design (spec §7): economic diameter iterative with EPANET + pressure checks, cost-optimal option via M12 optimiser, PN per pipe, BC / reducer proposals, profiles per pipe -> M10 (ventouses, vidanges, slopes, cover, water hammer), quantities and cost; every choice a CalcStep with its reason. Adapter ref_09 economic_diameter.
STEP R8 Outputs (spec §8): Word APD note (reuse M11 writer), Excel annexes (Chaâmba layout), DXF synoptic georeferenced, per-pipe profile DXF (M10), INP dynamic/static, KML with result colours, GeoJSON. CLI: `python -m hydra_etudes reseau-carte <project.json|file.kml|file.inp>` -> outputs/reseau-carte-<name>/. Demo project data/demo/reseau_carte_demo.json (synthetic village, about 30 pipes, 1 borehole, 1 reservoir, 6 standpipes, DEMO values).
STEP R9 Studio group "Réseau depuis la carte" (spec §2, §9): map editor (draw, snap, auto nodes/names, move, split, delete, undo/redo, scanned plan georeferencing with control points), Contrôles, Altitudes, Demandes, Calcul (map colours + 24 h slider), Dimensionnement (iterations before/after, cost), Profils, Équipements & PN, Quantités & coût, Livrables, Assistant panel (free AI: explains checks/warnings, proposes fixes as clickable actions, number guard, model shown). Presentation chapter 60 s. Known pain simple_install: document install in README in 5 lines.
STEP R10 Review: run everything; write docs/RUN_REPORT_V8.md: what was built, ref_09 item by item, Chaâmba rebuilt through M13 vs ref_07, demo village result (diameters before/after, PN, equipment, cost), speed on a 500-pipe synthetic network, what an engineer must confirm, how to run.

AFTER EACH STEP (you check): pytest ; python -m hydra_etudes validate ; python -m hydra_etudes demo ; from R8: python -m hydra_etudes reseau-carte data/demo/reseau_carte_demo.json. GREEN -> git status privacy check (nothing from data/real except chaamba, no PDFs, no keys) -> commit "<step>" + push. RED -> new sub-agent "fix only this", max 3 attempts, then write docs/RUN_LOG.md and STOP. Append every step to docs/RUN_LOG.md.

HARD RULES: never modify tests/reference/*.yaml or data/real/*; never weaken tests; ref_01-08 results must not change unless a step explains why; DEMO values only in config with comments; the AI never produces a result number; French outputs; PROTOTYPE label.
At the end tell me in 10 lines: what works, the demo village result, Chaâmba through M13 vs the study, and the commands to see it.
```

## 4. Resume prompt (if it stops)
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS_V8.md and docs/RUN_LOG.md. Continue the V8 orchestration from the first phase/step not marked GREEN (PHASE 0, then R1 to R10) with exactly the same rules.
```

## 5. See the result
```
python -m hydra_etudes reseau-carte data/demo/reseau_carte_demo.json
python -m hydra_etudes studio
```
In the Studio → **Réseau depuis la carte**:
1. **Carte**: click "Afficher la carte", then draw a pipe (click points, double-click to finish). Nodes appear and are named by themselves.
2. **Contrôles**: the list of problems; click one to zoom on it, then "Corriger".
3. **Calcul**: pressures in colour on the map; move the hour slider.
4. **Dimensionnement**: the diameters chosen and why; **Livrables**: download the Word, Excel, DXF, EPANET and Google Earth files.
To use your own network: export a path from Google Earth as KML (right-click → Save place as → .kml) and import it.

## 6. Honest limits
- Elevations from the free terrain model (30 m) are for a preliminary study only; an execution file needs a real survey (your PLs).
- Prices, dotations, pressure limits, J max, standpipe flow are DEMO until confirmed by an engineer / real price list.
- The pressure-driven and leakage options are for "what if" studies; the default stays the classic method of Tunisian studies.
