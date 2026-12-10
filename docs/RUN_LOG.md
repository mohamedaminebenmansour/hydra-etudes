# RUN LOG (PROTOTYPE – NOT FOR CONSTRUCTION)

Checks are run by the orchestrator with `.venv/Scripts/python.exe` after each step.
Baseline before the run: 235 tests passed, validation PASS, raft 14.20 m; no `demo` command existed.

## Step 2: realistic demo
- Status: GREEN (0 fix attempts)
- Tests: 239 passed | Validation: PASS, 0 exact RED (ref_01-04 100 % green; ref_02: 1 INCONS, 1 NOT-IMPL, as at baseline)
- Demo: 106 checks, 0 fail, 1099 steps | Raft: 8.45 m | Run time: 4.6 s
- Files: config/{foundation,hydraulics,ui_fr}.yaml, src/hydra_etudes/__main__.py, docs/{DEMO_DECISIONS,PROGRESS}.md,
  tests/{conftest,test_demo}.py (new), tests/test_{app,design_loop,m1_hydraulics,m6_foundation,outputs}.py
- Summary:
  1. Applied (a) ACC partial uplift, core_ratio 0.25 and (b) ag 0.10 g; population 900, fire reserve 30 m3; added the `demo` command.
  2. Five test files had the former demo inputs pinned; no expected value or assertion changed.
  3. OPEN for engineer: raft steel is designed from ELU/ELS only, not the earthquake case: 15.4 cm2/m provided at the bottom
     vs 14.4-23.0 by the sub-agent's side calculation. "0 fail" does not cover this (DEMO_DECISIONS.md section 6).

## Studio 1: API
- Status: GREEN (0 fix attempts)
- Tests: 261 passed | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1099 steps | Raft: 8.45 m | Run time: 5.3 s
- Files: src/hydra_etudes/{api,serialize}.py (new), studio/index.html (new), tests/test_api.py (new),
  src/hydra_etudes/{__main__,config,design_loop,m1b_epanet,m3_loads,m5_rc_design,pipeline,ui_data}.py,
  config/{rc_design,ui_fr}.yaml (comment moved, labels), pyproject.toml, docs/PROGRESS.md
- Summary:
  1. FastAPI server (localhost only), JSON contract, `python -m hydra_etudes studio`; M1b/M3 export series, no formula changed.
  2. Fixed M5 wall band `ok`, stored as text "True"/"False" (a failing band would have displayed as passing).
  3. OPEN: M1 levels always use the config water depth 3.55 m, M2/EPANET the real geometry: levels are inconsistent for
     volumes other than the 100 m3 demo (500 m3: overflow 123.55 m in M1 vs 126.15 m). fastapi/uvicorn are not in CLAUDE.md's library list.

## Studio 2: shell, pipeline animation, 3D tower, checks, inspector
- Status: GREEN (0 fix attempts)
- Tests: 270 passed | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1099 steps | Raft: 8.45 m | Run time: 4.6 s
- Files: studio/index.html, studio/css/*, studio/js/** (new), src/hydra_etudes/trace_links.py (new), tests/test_trace_links.py (new),
  src/hydra_etudes/{api,serialize}.py, config/ui_fr.yaml, tests/test_api.py, docs/PROGRESS.md
- Summary:
  1. Shell, Projet, Vue d'ensemble, Vérifications and inspector; sub-agent checked them in headless Edge at 1440x900 (no real GPU, 60 fps not measured).
  2. Inspector input links are matched by value (about 1690 of 4848 inputs linked), since the engine stores no source ids: a wrong link is possible.
  3. OPEN for engineer: two demo margins are almost zero: tower height 0.0 % (20 m for 20 m), shaft bending 0.009 % (8596 / 8597 kNm).

## Studio 3: Hydraulique + EPANET animations
- Status: GREEN after 1 fix attempt (first gate RED: 270 passed, 1 failed; plus 2 of 6 repeats of test_api.py with connection resets)
- Tests: 274 passed, test_api.py repeated 6 times clean | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1099 steps | Raft: 8.45 m | Run time: 4.2 s
- Files: studio/js/views/{hydraulics,epanet,parts}.js, studio/js/viz/{charts,diagrams,network,player}.js (new), studio/js/{app,views/overview}.js,
  studio/css/{app,tokens}.css, src/hydra_etudes/{api,m1_hydraulics,serialize}.py, tests/test_{api,m1_hydraulics}.py, docs/PROGRESS.md
- Summary:
  1. Both animated views work in headless Edge; hourly EPANET values have no CalcStep, so only the day's extremes open the inspector.
  2. Fix: with `Connection: close` the server now lets the client hang up first (large responses were cut on Windows loopback since Studio 1).
     The 230 s demo test was the PC sleeping (17:07:09-17:10:55 in the Windows event log): keep the PC awake during test runs.
  3. OPEN for engineer: EPANET places the tank at the minimum computed floor level, not at the tower height entered;
     25 of 26 demo pipes are below 0.5 m/s at peak hour and the engine has no check for it.

## Studio 4: Géométrie + Charges (vent, séisme Housner)
- Status: GREEN (0 fix attempts)
- Tests: 275 passed, test_api.py repeated 6 times clean | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1102 steps | Raft: 8.45 m | Run time: 4.2 s
- Files: studio/js/views/{geometry,loads}.js, studio/js/viz/{housner,section,towerloads}.js (new), studio/css/app.css, studio/js/app.js,
  studio/js/views/{epanet,hydraulics,overview,parts}.js, studio/js/viz/{diagrams,player,tower3d}.js,
  src/hydra_etudes/{m3_loads,serialize}.py, config/ui_fr.yaml (labels), tests/test_{api,m3_loads}.py, docs/PROGRESS.md
- Summary:
  1. Both views work in headless Edge, hover synced between section, list and 3D; the dome roof drawing was never run.
  2. Three new traced M3 steps for the drawings, used by no check: WIND.z_R, SEIS.d_i, SEIS.d_c. They also appear in the calculation note.
  3. OPEN for engineer: confirm the displacement formula d = q*Sd*(T/2pi)^2 (EC8-1 §4.3.4): 14.5 mm and 100.5 mm in the demo.

## Studio 5: Structure + Ferraillage + Fondation
- Status: GREEN (0 fix attempts)
- Tests: 280 passed, test_api.py repeated 6 times clean | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1134 steps | Raft: 8.45 m | Run time: 5.5 s
- Files: studio/js/views/{structure,rc,foundation}.js, studio/js/viz/{shaft,rebar,soil}.js (new), studio/css/app.css, studio/js/app.js,
  studio/js/views/{loads,parts}.js, studio/js/viz/player.js,
  src/hydra_etudes/{design_loop,m4_structure,m5_rc_design,m6_foundation,m8_quantities,m9_report,pipeline,serialize}.py,
  config/outputs.yaml (title), tests/test_{api,m4_structure,m5_rc_design,m6_foundation,outputs}.py, docs/PROGRESS.md
- Summary:
  1. Three views work in headless Edge on three projects; their red (failing check) states were never seen on screen.
  2. New traced outputs only (deformed shape, M_stab, As_prov, steel ratios = note section 11.7); no existing formula or check changed.
  3. OPEN for engineer: bottom slab 265 kg/m3 of steel (others 42-60); no hoop steel calculated in the wall freeboard;
     shaft M_Rd uses the required steel (69.0 cm2), not the provided one (74.1 cm2), hence the "100 %" shown.

## Studio 6: Livrables + Validation + Présentation (studio v1)
- Status: GREEN (0 fix attempts; sub-agent interrupted once by PC hibernation 21:54-23:37, then resumed)
- Tests: 306 passed, test_api.py repeated 6 times clean | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1134 steps | Raft: 8.45 m | Run time: 6.4 s
- Files: src/hydra_etudes/previews.py, studio/js/views/{deliverables,validation,presentation}.js, tests/test_previews.py (new),
  src/hydra_etudes/{api,m7_drawing,serialize}.py, config/outputs.yaml (display), studio/index.html, studio/css/app.css, studio/js/{api,app,state}.js,
  studio/js/views/{module,overview,parts,project,rc}.js, studio/js/viz/{rebar,shaft,soil}.js, tests/test_api.py, docs/PROGRESS.md
- Summary:
  1. Downloads, previews, validation view and 3-minute presentation work in headless Edge; red states checked on two failing projects and display faults fixed.
  2. Not checked: other browsers, the DXF in a CAD program, the presentation on a failing project. Note, Excel and DXF texts are in English.
  3. OPEN (engine, unchanged): bars that do not fit mark the element not OK but have no CalcStep, so the checks total misses them;
     in Word/Excel the OK mark of some raft and slab rows ignores the shared shear check.

## Step 4: AI layer (text -> project)
- Status: GREEN (0 fix attempts). ANTHROPIC_API_KEY not set: MOCKED TESTS ONLY, never run against the real API
- Tests: 334 passed, test_api.py repeated 6 times clean | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1134 steps | Raft: 8.45 m | Run time: 5.0 s
- Files: src/hydra_etudes/ai_layer.py, config/ai.yaml, tests/test_ai_layer.py (new), src/hydra_etudes/{api,app,config,ui_data}.py,
  config/ui_fr.yaml, studio/js/api.js, studio/js/views/{project,presentation}.js, studio/css/app.css, docs/PROGRESS.md
- Summary:
  1. "Décrivez votre projet" in the Studio and Streamlit: values read and assumptions are listed, nothing runs before confirmation.
  2. Only the tool input is used, validated by ProjectInput; the key is read from the environment only. Without a key the box is disabled with a message.
  3. `anthropic` was in pyproject.toml but not installed: now installed in .venv; other machines must reinstall the dependencies.

## Step 5: final review (engine, outputs, AI layer, apps, Studio)
- Status: GREEN (0 fix attempts). "Prompt 11" was not found on this PC: the orchestrator wrote a replacement prompt
- Tests: 357 passed, test_api.py repeated 6 times clean | Validation: PASS, 0 exact RED (unchanged)
- Demo: 119 checks, 0 fail, 1147 steps | Raft: 8.45 m | Run time: 5.2 s
- Files: docs/REVIEW.md, tests/test_review.py (new), src/hydra_etudes/{__main__,api,app,design_loop,m1b_epanet,m4_structure,m5_rc_design,
  m6_foundation,m7_drawing,models,pipeline,report_xlsx,ui_data}.py, config/{checks,outputs,ui_fr}.yaml, .streamlit/config.toml,
  studio/js/views/{checks,deliverables,overview,parts,presentation}.js, studio/js/viz/rebar.js, docs/{DEMO_DECISIONS,PROGRESS}.md
- Summary:
  1. 16 defects fixed, no formula or demo input changed; 13 new checks that the chosen bars fit (106 -> 119).
     Larger tanks (300 and 1000 m3 rechecked) now show red where they wrongly showed 0 failures.
  2. 14 points left to the engineer (REVIEW.md section 2), including one remaining wrong green (E1, EPANET tank height).
  3. INCIDENT: the review sub-agent force-killed three python.exe processes (PIDs 11740, 40588, 43676) without checking what they were.
     43676 was not its own: it was already listening on 127.0.0.1:8765 before the review started. The program could not be identified.

# V5 network module (M10)

## Phase 0: setup
- Pack v5: the 9 files are byte-identical to hydra-pack-v5.zip. It was already spread in the repo (no `_pack_v5/` folder).
  Fixed: NEXT_STEPS_V5.md moved from the root to docs/; private rules added to .gitignore; PDFs moved from data/real/ to data/real/pl_pdf/.
- PDFs in data/real/pl_pdf/ : 6
  1. `PL-06_1.pdf` (75 pages, text) : reference parser reads 0 points
  2. `PL-06_11-08-2025 (2).pdf` (45 pages, text) : reference parser reads 0 points
  3. `PL-07_1.pdf` (26 pages, scan without text layer) : not readable without OCR
  4. `PL-07_11-08-2025_1.pdf` (22 pages, text) : the source of the reference CSV, 235 points, point 125 corrected. Copied by the orchestrator from Downloads (it was missing)
  5. `PL-07_11-08-2025_2.pdf` (17 pages, text, next part PK13+) : reference parser reads 0 points. Also copied from Downloads
  6. `PL-08.pdf` (14 pages, text) : reference parser reads 0 points
- Not copied: `PL-07_13-05-2025.pdf` (older revision, 38 MB, pypdf token limit).
- Tests: 3 older tests assumed exactly 4 reference files. The count now follows the files; grey items are accepted only for
  ref_05 and ref_06 (PENDING_REFS in tests/test_references.py), to be emptied in R4.

## R1: data + pipes
- Status: GREEN (0 fix attempts)
- Tests: 472 passed; copy without private data: 470 passed, 2 skipped | Validation: PASS, 0 exact RED; ref_06 12/12; ref_05 8 OK, 12 not implemented yet
- Demo: 119 checks, 0 fail (unchanged) | Key numbers: SDR11 = PN16, SDR17 = PN10; largest depth gap on PL-07 0.01 m (limit 0.06)
- Files: src/hydra_etudes/m10_reseau/{__init__,profile,pipes,pv_reception}.py, config/{pipes,network_criteria}.yaml, {config,validation,validation_registry,ui_data}.py,
  studio/js/views/validation.js, tests/test_m10_{pipes,profile}.py, tests/test_{config,references,validation}.py, docs/PROGRESS.md
- Summary:
  1. Profile loader, PE100 catalogue and PV reception checks; a reference without its private data is "SKIPPED – données privées absentes".
  2. Wall and diameter tolerance tables were typed from memory of EN 12201-2: check them against the supplier catalogue.
  3. To confirm: test pressure uses the mean wall (ref_06) while ISO 1167-1 may ask for the minimum wall; the PV test duration is not checked.

## R1b: PDF import
- Status: GREEN (0 fix attempts)
- Tests: 492 passed; copy without private data: 488 passed, 4 skipped | Validation: PASS, 0 exact RED (unchanged) | Demo: 119 checks, 0 fail
- import-pl: 6 PDFs, 5 read, 30 profiles written (points read/printed):
  PL-07 part 1: 235/235, 5940 m, DE160 PN16 | PL-07 part 2: 195/195, 3 conduits | PL-06_1: 811/812, 14 conduits |
  PL-06 (11-08-2025): 453/454, 8 conduits | PL-08: 168/168, 4 conduits | PL-07_1: scan without text, OCR needed, no profile
- Files: src/hydra_etudes/m10_reseau/{pdf_import,__init__}.py, src/hydra_etudes/__main__.py, config/network_criteria.yaml, pyproject.toml,
  tests/test_m10_pdf_import.py, docs/PROGRESS.md
- Summary:
  1. PL-07 part 1 equals the reference CSV on every number. Text positions replaced the text order, so the other layouts are read too.
  2. 4 printed PKs corrected, 2 inconsistent depths flagged, 32 missing "projet" levels deduced from TN - depth; all noted on their row.
  3. For the owner: sheets missing on 3 conduits; the two PL-06 PDFs overlap and differ (which one is valid?); DE/PN change points are not readable.
     Three ref_05 equipment positions differ from what the PDF import reads (to review in R3; ref_05 not modified).

## R2: hydraulics
- Status: GREEN (0 fix attempts)
- Tests: 523 passed; copy without private data: 517 passed, 6 skipped | Validation: PASS, 0 exact RED; ref_05 18 OK, 2 not implemented (water hammer)
- Demo: 119 checks, 0 fail (unchanged) | import-pl: 30 profiles
- PL-07 (DEMO H0 452 m, Q 8 L/s): DI 130.8 mm, V 0.595 m/s, head loss 15.88 m (16.67 m with 5 % singular), P static max 8.74 bar (PN16 OK),
  P dynamic min 11.40 m (limit 10 m), EPANET difference 0.47 %, no break-pressure tank needed
- Files: config/{network_scenarios,network_criteria}.yaml, src/hydra_etudes/m10_reseau/{scenarios,hydraulics,epanet,__init__}.py,
  src/hydra_etudes/{config,validation_registry}.py, tests/test_m10_hydraulics.py, tests/test_references.py, docs/PROGRESS.md
- Summary:
  1. Each DE, PN, H0 and Q carries its origin (read on the plan, config, or DEMO value to confirm with the owner).
  2. All 30 profiles run; 8 fail the minimum pressure with the DEMO H0 (ground + 30 m) and are shown as fails. No PN is exceeded.
  3. PL-07 passes with only 1.4 m of margin on H0, and the loss between BC2 and its first point (OSD-6) is not counted.

## R3: geometry + equipment
- Status: GREEN (0 fix attempts). No threshold was tuned: the DEMO values of the spec are kept
- Tests: 544 passed; copy without private data: 536 passed, 8 skipped | Validation: PASS, 0 exact RED; ref_05 31 OK, 2 not implemented (water hammer)
- Demo: 119 checks, 0 fail (unchanged) | import-pl: 30 profiles
- PL-07: 4/4 reference slope blocks match; 5 blocks below the minimum slope, 1 cover above 1.50 m (remarks);
  real ventouses 5/5 and vidanges 4/4 found (recall 9/9), 15 proposed, 6 extras (precision 60 %)
- Files: src/hydra_etudes/m10_reseau/{slope_blocks,equipment,scenarios,__init__}.py, src/hydra_etudes/{validation,validation_registry,ui_data}.py,
  config/network_criteria.yaml, tests/test_m10_slope_equipment.py, tests/test_references.py, docs/PROGRESS.md
- Summary:
  1. The validator now tests the reference blocks that have no `expected` key instead of ignoring them.
  2. Other profiles: 43 of 44 printed ventouses found, 58 proposed. Vidanges are printed on PL-07 only, so that rule rests on 4 cases.
  3. Three ref_05 equipment positions differ from the PDF by 5 to 42 m, and our proposals fall on the PDF ones: owner to confirm.

## R4: water hammer + quantities
- Status: GREEN (0 fix attempts). The grey exception added in phase 0 (PENDING_REFS) is removed
- Tests: 561 passed; copy without private data: 550 passed, 11 skipped | Validation: PASS, 0 exact RED; ref_05 33/33, ref_06 12/12
- Demo: 119 checks, 0 fail (unchanged) | import-pl: 30 profiles
- PL-07 (DEMO H0 and Q), instantaneous closure: celerity 341 m/s, surge 20.70 m, max 10.81 bar (OK for PN16),
  min -9.30 m against a limit of -7.40 m: CAVITATION CHECK FAILS. Minimum closure time 38 s; 40 s passes
- Quantities PL-07: 6237 m of pipe, 4381 m3 excavation, 8 ventouses, 7 vidanges; total 451,981 TND with invented DEMO prices
- Files: src/hydra_etudes/m10_reseau/{water_hammer,quantities,scenarios,__init__}.py, src/hydra_etudes/{config,validation_registry}.py,
  config/{network_costs,network_criteria,network_scenarios,pipes}.yaml, tests/test_m10_water_hammer_quantities.py, tests/test_references.py, docs/PROGRESS.md
- Summary:
  1. 30 profiles: none exceeds 1.25 PN; 14 fail cavitation with instantaneous closure (8 of them already fail the steady pressures).
  2. Where cavitation fails, column separation can exceed the Joukowsky value: the max pressure is then not an upper bound.
  3. To confirm: real closure times, k = 1.25, the 2 m margin above vapour pressure, PE modulus 1.1 GPa, all prices.

## R5: outputs for one profile
- Status: GREEN (0 fix attempts)
- Tests: 578 passed; copy without private data: 566 passed, 12 skipped | Validation: PASS, 0 exact RED (unchanged)
- Demo: 119 checks, 0 fail (unchanged) | import-pl: 30 profiles
- reseau PL-07: 20 DXF sheets (0 ezdxf audit errors), 1551 steps, 1 check of 9 fails (cavitation, instantaneous DEMO closure), 1.6 s
- Files: config/network_outputs.yaml, src/hydra_etudes/m10_reseau/{bundle,drawing,workbook,note,outputs,scenarios,__init__}.py,
  src/hydra_etudes/{__main__,config}.py, tests/test_m10_outputs.py, docs/PROGRESS.md
- Summary:
  1. `python -m hydra_etudes reseau <profile.csv>` writes the DXF, Excel, note, EPANET file, chart, results and trace in outputs/reseau-<name>/.
  2. Differences from the real drawing: no plan view (no coordinates), the grade line takes its place, 3 pressure bands added.
  3. The DXF was checked with ezdxf only, never opened in AutoCAD. The reference CSV has no equipment: use the imported PL-07 profile for that.

## R5b: batch on all profiles
- Status: GREEN (0 fix attempts)
- Tests: 589 passed; copy without private data: 576 passed, 13 skipped | Validation: PASS, 0 exact RED (unchanged)
- Demo: 119 checks, 0 fail (unchanged) | import-pl: 30 profiles | reseau PL-07: 20 sheets, 1 check of 9 fails (cavitation)
- reseau-batch: 30 calculated, 0 crashed, 1 PDF without profile (scan), 29 s. Failed checks: cavitation 14 profiles,
  dynamic pressure 8, service pressure 8, printed depth inconsistent 2; 14 profiles pass everything with DEMO values
- Files: src/hydra_etudes/m10_reseau/{batch,batch_xlsx}.py, src/hydra_etudes/__main__.py, config/network_outputs.yaml, tests/test_m10_batch.py, docs/PROGRESS.md
- Summary:
  1. outputs/reseau-synthese.xlsx and .json: one row per conduit, with checks, equipment found, flags and origin of H0 and Q.
  2. 6 likely duplicate pairs between the two PL-06 PDFs: 47,429 m in total, about 41,803 m with common stretches counted once.
  3. All H0 and Q are DEMO values, so every pressure verdict (pass or fail) is an example until the owner gives the real ones.

## R6: Studio network views
- Status: GREEN (0 fix attempts; the sub-agent was interrupted once by the usage limit, then resumed)
- Tests: 629 passed; copy without private data: 615 passed, 14 skipped | Validation: PASS, 0 exact RED (unchanged)
- Demo: 119 checks, 0 fail (unchanged) | reseau PL-07: 20 sheets, 1 check fails (cavitation) | reseau-batch: 30 calculated, 0 crashed (unchanged)
- Live server check by the orchestrator: list, profile, grid and DXF served; path traversal 404; foreign host 400
- Files: src/hydra_etudes/m10_reseau/{grid,studio,hydraulics}.py, src/hydra_etudes/{api,previews}.py, config/{ui_fr,network_outputs}.yaml,
  studio/ (8 net* views, viz/longprofile.js, shared files), data/demo/DEMO_profil_synthetique.*, tests/test_m10_studio.py, docs/PROGRESS.md
- Summary:
  1. Seven network views with a profile selector, Q / H0 / closure sliders on calculated nodes only, and a 1-minute presentation chapter.
  2. The sub-agent viewed them in headless Edge. Without private data, a synthetic demo profile is shown.
  3. The map is a placeholder (no coordinates). The older Studio parts still load KaTeX, Plotly and Three from a CDN, so they need internet.

## R7: DXF import
- Status: GREEN (0 fix attempts)
- Tests: 655 passed; copy without private data: 639 passed, 16 skipped | Validation: PASS, 0 exact RED (unchanged)
- Demo: 119 checks, 0 fail (unchanged) | reseau PL-07: 20 sheets, 1 check fails (cavitation) | reseau-batch: 30 calculated, 0 crashed (unchanged)
- Round trip on synthetic and PL-07 profiles: PK, TN and projet identical to the centimetre
- Files: src/hydra_etudes/m10_reseau/{dxf_import,geo,pdf_import,studio}.py, src/hydra_etudes/{__main__,config}.py, config/{network_dxf,ui_fr}.yaml,
  studio/js/viz/routemap.js, studio/js/views/netmap.js, studio/css/app.css, tests/test_m10_dxf_import.py, README.md, pyproject.toml, .gitignore, docs/PROGRESS.md
- Summary:
  1. `import-dxf` was tried on generated drawings only: layer and attribute names are guesses until a real Covadis DXF is read.
  2. EPSG 22391 (Nord Tunisie) is the onshore system; 22332 is registered for offshore Tunisia. Map accuracy is about 14 m.
  3. The map draws the route offline; OpenStreetmap tiles are requested only after a click. *.dxf and *.dwg are now gitignored.

## R8: final review and report
- Status: GREEN (0 fix attempts)
- Tests: 657 passed; copy without private data: 641 passed, 16 skipped | Validation: PASS, 0 exact RED; ref_05 33/33, ref_06 12/12
- Demo: 119 checks, 0 fail (unchanged) | reseau PL-07: 20 sheets, 1 check of 9 fails (cavitation) | reseau-batch: 30 calculated, 0 crashed
- Files: docs/RUN_REPORT_RESEAU.md, src/hydra_etudes/m10_reseau/{scenarios,bundle,workbook}.py, config/network_outputs.yaml,
  tests/test_m10_{hydraulics,outputs}.py, docs/PROGRESS.md
- Summary:
  1. Two defects fixed: pipes with two printed PN now also get an envelope calculation (3 profiles); an incomplete profile no longer reads as fully verified.
  2. The sub-agent recalculated PL-07 with a separate script that does not use the engine: same values.
  3. All H0, Q and closure times are DEMO. The questions for the owner are in RUN_REPORT_RESEAU.md section 8.

# Map of the Chaâmba study (M11 §4), steps M1-M5 + Presentation (2026-12-05/06)
Setup: spec_M11_etude_aep.md, NEXT_STEPS_V6.md and data/real/chaamba/ copied from the pack folder `-pack-v6/` (gitignored). ref_07 not copied yet (V6 phase 0).

## M1: network solver + API
- Status: GREEN (0 fix attempts) | Tests: 669 passed | Validation: PASS, 0 exact RED
- Tree solver (Hazen-Williams, exponent 1.85 for Chaâmba, 1.852 default), GET /api/etude/{name}/network. Pressures vs nodes.csv: dynamic max 0.10 m (node 29), static 0.004 m; flows exact.
- PN rule « static > 100 m -> PN16 » gives pipes 9 AND 10 (node 2 = 100.99 m); the study keeps pipe 9 in PN10. Not tuned: owner to decide.

## M2: view « Réseau – Schéma »
- Status: GREEN (0 fix attempts) | Tests: 675 passed | Validation: PASS
- Tree layout in Python (layout.py), toggle Statique / Dynamique, velocity colours, width by DE, inspector with the steps. Seen in headless Edge.

## M3: view « Réseau – Carte »
- Status: GREEN (0 fix attempts) | Tests: 679 passed | Validation: PASS
- Leaflet 1.9.4 (unpkg, SRI checked against leafletjs.com), OSM + Esri World Imagery, loaded only after the consent click. No coordinates: banner + area circle at Dahmani (35.94 N, 8.83 E, « à confirmer »).

## M4: « Placer les nœuds »
- Status: GREEN (0 fix attempts) | Tests: 693 passed | Validation: PASS
- POST /api/etude/{name}/nodes_xy (validated, atomic write), drag, live lengths vs pipes.csv (orange > 30 %), Enregistrer / Annuler. Layer-control radios fixed.

## M5: elevation check (optional)
- Status: GREEN (0 fix attempts) | Tests: 711 passed | Validation: PASS
- OpenTopography COP30 as AAIGrid (no GDAL), cache data/cache/ (gitignored), POST only on the button; without OPENTOPOGRAPHY_API_KEY: disabled message. Not run against the real API (no key here).

## M6: Presentation chapter « Étude Chaâmba »
- Status: GREEN (0 fix attempts) | Tests: 714 passed | Validation: PASS | Demo: raft 8.45 m (unchanged)
- 4 scenes × 15 s (Presentation 22 scenes, 300 s); never clicks the map consent; degrades to a message without the data.

# V6 « Étude AEP de A à Z » (docs/NEXT_STEPS_V6.md), validated on the real Chaâmba study

## PHASE 0: setup
- Status: GREEN (0 fix attempts) | Tests: 714 passed | Validation: PASS, 0 exact RED; ref_07 0/19 (all NOT IMPLEMENTED) | Demo: raft 8.45 m
- The pack folder is `-pack-v6/` (not `_pack_v6`), gitignored. Docs and data were already copied by the map run; ref_07 copied to tests/reference/.
- .gitignore: `data/real/` -> `data/real/*` + `!data/real/chaamba/` (git cannot re-include a folder under an excluded folder). Checked: only the 7 Chaâmba files appear; PL PDFs, profiles and zaghdoud stay hidden.
- tests/test_references.py: PENDING_REFS = {ref_07_chaamba} (grey only, as in V5 phase 0). STEP E6 MUST EMPTY IT.

## E1: project + demand
- Status: GREEN (0 fix attempts) | Tests: 728 passed | Validation: PASS, 0 exact RED; ref_01-06 unchanged; ref_07 48 OK (monthly_pumping 24 × 2), 17 grey | Demo: raft 8.45 m
- Files: m11_etude_aep/{study_input,demand}.py, validation.py (`source: "<file> <column>"` expected = one item per CSV row; missing file = grey), validation_registry.py (m11_demand_adapter), config/etude_aep.yaml, tests/test_m11_demand.py
- Summary:
  1. Monthly table from the study's annual volume: 24 rows within 0.11 %.
  2. Needs NOT reproduced (−19 % in 2002, −11 % in 2017): the report gives no livestock dotation and no loss rate; DEMO values kept, not tuned.
  3. 5 INCONSISTENT notes: reservoir 50/20 m3, rising main 3124/2783 m, DE75 or DE110, network length 8512.93/8514/8415, pump hours 2002 8.0 h vs 7.69 h.

## E2: reservoir behaviour
- Status: GREEN (0 fix attempts) | Tests: 742 passed | Validation: PASS, 0 exact RED; ref_01-06 unchanged; ref_07 146 OK, 14 grey | Demo: raft 8.45 m
- Files: m11_etude_aep/reservoir_behaviour.py, validation.py (`tol_abs` now applied: it was ignored = tolerance 0), validation_registry.py (m11_reservoir_adapter), config/etude_aep.yaml (`reservoir_behaviour`), tests/test_m11_reservoir.py
- Summary:
  1. 96 hourly volumes of the 4 cases reproduced (max 0.004 m3, study rounding); never empty; min 2.78 m3 (été 2017).
  2. The study pumps at 19 h in 3 cases, inside the STEG peak 19-23 h (or at 23 h in hiver 2002 with the other hour convention): check `pointe_STEG` fails, remark, not changed.
  3. Auto schedule: same hours, never empty, no pumping in the peak, min volume higher in all 4 cases.

## E3: pumping
- Status: GREEN (0 fix attempts) | Tests: 754 passed | Validation: PASS, 0 exact RED; ref_01-06 unchanged; ref_07 148 OK, 12 grey | Demo: raft 8.45 m
- Files: m11_etude_aep/pumping.py (reuses the M10 head-loss functions and pipes.select), validation_registry.py (m11_pumping_adapter), config/etude_aep.yaml (`pumping`, `projects.chaamba.pumping`), tests/test_m11_pumping.py
- Summary:
  1. Static lift of the surface pump 100.14 m (exact). Submersible 115.95 m; total 216.09 m.
  2. HMT of the surface pump with DEMO margin 10 %: DE75 117.0 m (Colebrook) / 119.5 m (HW), DE110 111.2 / 111.5 m: none explains 132 m (approx item green at 25 %). The submersible HMT 129.7 m is within 1.7 % of 132 m: 132 m may be the submersible's HMT, to confirm.
  3. One check fails: submersible absorbed power 2.31 kW > 2.2 kW installed, with DEMO efficiency 0.55 (not tuned).

## E4: network
- Status: GREEN (0 fix attempts) | Tests: 762 passed | Validation: PASS, 0 exact RED; ref_01-06 unchanged; ref_07 223 OK, 5 grey, 1 info | Demo: raft 8.45 m
- Files: m11_etude_aep/{epanet (new), network, project}.py, validation_registry.py (m11_network_adapter), config/etude_aep.yaml (`flow_checks`, `epanet`, note `distribution.pn_rule`), tests/test_m11_{network,demand}.py
- Summary:
  1. Dynamic: flows exact, V 0.005 m/s, J 0.42 %, HGL / pressure 0.101 m; static pressure 0.004 m (exponent 1.85). WNTR (1.852) vs our 1.852: 0.096 m; vs study: within 1.0 m (max 0.70 m).
  2. J > 10 m/km ("HI") on pipes 1, 3, 9, 11: exactly the study's set.
  3. pn_choice left GREY (not compared): the study's rule > 100 m also gives pipe 9 PN16 (node 2 = 100.99 m), the study keeps PN10; INCONSISTENT note added. ref_07 says `exact`, so the item cannot be green without tuning. BLOCKS E6 (PENDING_REFS must be emptied): owner decision needed (ref_07 `pn_choice` status -> inconsistent, or confirm pipe 9).

## E5: water hammer + quantities
- Status: GREEN (0 fix attempts) | Tests: 778 passed | Validation: PASS, 0 exact RED; ref_01-06 unchanged; ref_07 225 OK, 3 grey, 1 info | Demo: raft 8.45 m
- Files: m11_etude_aep/{water_hammer,quantities}.py (reuse M10 celerity, Joukowsky, Michaud, masses, prices), validation_registry.py, config/etude_aep.yaml (`water_hammer`, `quantities`), tests/test_m11_{water_hammer,quantities}.py
- Summary:
  1. Surge at the pump: DE75 PN16 11.70 m (a = 340 m/s, calculated) vs study 13.77 m (approx green); with a = 400 m/s exactly 13.77 m: the study likely used 400 m/s and DE75. DE110: 3.73 m. Protection required for DE75 (agrees with the study's air vessel).
  2. Total length 8512.93 m exact. Per DE/PN: 4 of 6 keys equal; DE90 differs only by pipe 9 (PN conflict). With pipe 9 in PN10 (info only) all equal the study.
  3. Still grey (exact items that cannot be green without editing ref_07 or tuning): pn_choice, by_DE_PN_m (pipe 9), protection_effect (status exact but no expected value in ref_07).

## E6: comparison + outputs
- Status: GREEN (0 fix attempts), with 3 items waiting for the owner | Tests: 791 passed | Validation: PASS, 0 exact RED; ref_01-06 unchanged; ref_07 225 OK, 3 grey, 1 info | Demo: raft 8.45 m
- `etude-aep data/real/chaamba/project.yaml`: exit 0, 1.8 s, 1640 steps, 13 of 128 checks not satisfied (HI pipes 1, 3, 9, 11; static > 100 m at 2 and 24; STEG peak × 3; DE75 surge + cavitation; submersible power; 2002 hours in the data). outputs/etude-chaamba/: note_apd.docx, annexes_etude.xlsx, synoptique_reseau.dxf (audit 0), comportement_reservoir.png, reseau_{dynamique,statique}.inp, trace.json, results.json
- Files: m11_etude_aep/{study,compare,bundle,note,workbook,drawing,outputs}.py, __main__.py, config/etude_aep.yaml (`compare`, `outputs`), tests/test_m11_outputs.py, tests/test_references.py
- Comparison: 283 values, 10 tables: 260 OK, 4 APPROX, 6 INCONSISTENT, 9 NON REPRODUIT (8 demand rows: no livestock / loss data; DE110 surge), 4 À DÉCIDER.
- PENDING_REFS (whole ref_07) replaced by PENDING_ITEMS = exactly 3 items (pn_choice, by_DE_PN_m, protection_effect): stricter. OWNER DECISION NEEDED: ref_07 status of these 3 items, or confirm the PN of pipe 9.

## E7: Studio « Étude Chaâmba » views + Presentation
- Status: GREEN (1 fix attempt) | Tests: 807 passed | Validation: PASS, 0 exact RED; ref_07 225 OK, 3 grey (owner), 1 info | Demo: raft 8.45 m | etude-aep: exit 0
- Map part was already done (M1-M6). New: GET /api/etude/{name}/study (studio_study.py, cached until a data file changes), views Besoins, Réservoir (24 h animation, study vs auto schedule, STEG band), Pompage, Coup de bélier (study envelopes vs ±ΔH), Quantités, Comparaison (filters, 3 « À DÉCIDER »). Presentation chapter: 5 scenes, 60 s (whole: 23 scenes, 300 s); map consent never clicked.
- Fix 1: `etude-aep` crashed (exit 1, UnicodeEncodeError) when its output is a cp1252 console or redirected, on « ≤ » in a check title; files were written before. __main__.py now replaces unencodable characters on stdout / stderr (all commands); test_cli_cp1252_output_does_not_crash (fails without the fix).

## E8: review and report
- Status: GREEN (0 fix attempts) | Tests: 809 passed | Validation: PASS, 0 exact RED; ref_07 225 OK, 3 grey (owner), 1 info | Demo: raft 8.45 m | etude-aep: exit 0
- Files: docs/RUN_REPORT_V6.md (new), m11_etude_aep/{pumping,studio_study}.py, validation_registry.py, tests/test_m11_{network,pumping,studio_study}.py
- Summary:
  1. Two defects fixed: the M11 adapters left the adopted value out of the alternatives, so « closest » named exponent 1.852 although 1.85 is closer (notes only); the DE110 rising-main length « check » compared 3124 m with itself (now an info step: 1639 steps, 127 checks, still 13 fail).
  2. Recomputed outside the engine: pressures at 18 / 24 / 311, hiver 2002 volumes, DE75 surge (11.70 m; 13.77 m with a = 400 m/s), lengths per DE: equal to the engine.
  3. Owner: pipe 9 PN (pn_choice, by_DE_PN_m), protection_effect expected value, rising-main diameter / length, coordinates of the 13 nodes, one DEM run with a key.
V6 FINISHED: E1-E8 GREEN.

# V7 « Nouveau réservoir » (docs/NEXT_STEPS_V7.md)

## PHASE 0: setup
- Status: GREEN (0 fix attempts) | Tests: 810 passed | Validation: PASS, 0 exact RED; ref_01-07 unchanged; ref_08 0/13 (all NOT IMPLEMENTED) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m (unchanged)
- The pack folder is `-pack-v7/` (not `_pack_v7`); both names gitignored. Copied: spec_M12_nouveau_reservoir.md, spec_M12_llm_gratuit.md, NEXT_STEPS_V7.md -> docs/; ref_08 -> tests/reference/; data/templates/reservoir_existant/ (committed).
- .gitignore checked: data/real/* private except data/real/chaamba/; data/templates/ not ignored.
- docs/controle (3 files) and docs/core (4 files) belong to another project: copied to ../hydra-docs-autre-projet/ (was empty; 7 files checked there), then `git rm`.
- tests/test_references.py: PENDING_REFS = {ref_08_nouveau_reservoir} (grey only). STEP N7 MUST EMPTY IT.
- Ollama: running at http://localhost:11434. Installed: deepseek-coder:6.7b, qwen2.5-coder:7b, llama3:latest, mistral:latest, llama2:latest.
  Order gemma4:12b, qwen3.5:4b, llama3, mistral: gemma4:12b and qwen3.5:4b not installed -> chosen **llama3** (coder models excluded, no :cloud model installed).
- config/ai.yaml: provider ollama, ollama.url http://localhost:11434 (+ chat_path /api/chat), model llama3, temperature 0.1, json_output true (format = schema), timeout_s 120 (global), models_preference, cloud_models_allowed [] (« données envoyées hors du PC: démo uniquement »). Ollama down or bad answer -> rules + visible notice (existing path, now tested on the shipped config).
- Tests never reach a real model: tests/conftest.py autouse fixture sets ai_layer.configured -> rules (tests that choose a provider override it). Former assertion « shipped provider = rules » replaced by test_shipped_provider_is_local_ollama_with_rules_fallback (local URL, no coder / :cloud model, fallback with notice).

## N1: columns support
- Status: GREEN (0 fix attempts) | Tests: 830 passed | Validation: PASS, 0 exact RED; ref_01-07 unchanged; ref_08 2 OK (columns_portal), 11 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m (unchanged)
- Files: m12_reservoir/{columns_frame,columns_design,columns_foundation}.py (new), config/columns.yaml (new), m2_geometry, m3_loads (Housner from frame K), m4_structure (NotImplementedError removed), m5_rc_design, design_loop (columns branch), models (4 fields, defaults from columns.yaml), config, validation_registry, ai_layer (column fields not listed as assumptions for a shaft), ui_data, app, ui_fr.yaml, tests/test_m12_columns.py
- Portal (ref_08): V 25.02 kN/column (hand 25, +0.07 %), base M 50.16 kNm (hand 50, +0.32 %).
- Demo tank on 6 vertical columns, 3 rings, footings: loop converged, 128 checks, 0 fail; K 5555 kN/m, T_full 1.23 s (PyNite modal equal); column N 782 kN, M 97.7 kNm, 7 HA12; P-Delta ~1.02; windward column -27.7 kN (ACC2 empty) held by footing + soil.
- OPEN (engineer): rigid deck = ring/radial beams ×100 stiffness, fixed bases, no wind shielding; buckling k 0.7; tie force max(N/12, 20 kN), uplift FS 1.0: all DEMO. pipeline.py still 501 for columns (note, plans, Studio: later steps).

## N2: ground / semi-buried circular tank
- Status: GREEN (0 fix attempts) | Tests: 846 passed | Validation: PASS, 0 exact RED; ref_01-07 unchanged; ref_08 6 OK, 7 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m (unchanged)
- Files: m12_reservoir/{ground_design,ground_foundation}.py, config/ground_tank.yaml (new), tests/test_m12_ground.py (new); m2_geometry (GroundGeometry), m3_loads (title), m6_foundation (soil_checks extracted, same steps), design_loop (ground branch, no M4), validation_registry (2 adapters), config.py
- ref_08: hoop T 200.0 kN/m, As 12.12 cm2/m; uplift 1764.9 kN; rule G 1500 -> FS 0.850 FAIL, G 2000 -> FS 1.133 PASS (all = hand).
- 100 m3: semi-buried (raft -2 m, water table -1 m) wall 0.20, raft Ø7.40×0.30, uplift FS 2.29, 91 checks 0 fail; ground 85 checks 0 fail. Uplift case: raft 0.30 -> 0.60 m, FS 1.107. 600 m3: 2 cells, partition 0.45 m.
- OPEN (engineer): pinned-base factors 0.5/0.6, K0 0.5, γsat 20 (DEMO); ground-tank seismic Housner with rigid K (Ti ≈ 0, lower than elastic ag·S; EC8-4 A.3.2 to do); 600 m3 partition bar check fails (bars do not drive sizing); raft rigid, soil modulus 20 MPa DEMO. Not yet in ProjectInput / pipeline / Studio (N4-N9).

## N3: durability and pathology checks
- Status: GREEN (0 fix attempts) | Tests: 864 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged (ref_08 6 OK, 7 grey) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m (unchanged)
- Files: m12_reservoir/durability.py, config/durability.yaml, tests/test_m12_durability.py (new); config.py, config/outputs.yaml (note 11.8.x), m12_reservoir/__init__.py
- Choice: separate `durability.run(design, hyd)` called by the M12 workflow, not by design_loop / pipeline: demo and ref_01-07 cannot change. Durability does not drive the loop yet. Crack option (EN 1992-3) OFF by default.
- 100 m3, 4 types: overflow 5.97 L/s ≥ inlet 3.20 L/s; drain 458 s (elevated) / 1572 s (ground); waterstop 58.4 m, 4 puddle flanges; columns bracing stiffness ratio 1.68.
- FINDING: shaft demo bottom slab HA25 -> clear cover 2.75 cm < 3 cm (fails in M12 durability, not in the demo). Crack option class 1 ON: band 1 wk 0.214 > 0.136 mm on every type.
- OPEN (engineer): cover vs bar size (raise cover / cap bars / let durability drive the loop?); switch crack control on and which class; XC4 asks C30/37 while the engine uses fc28 25 MPa; overflow head, Cd 0.6, vents: DEMO.

## N4: levels, types, intake
- Status: GREEN (0 fix attempts) | Tests: 894 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | etude-aep Chaâmba: exit 0
- Files: config/{intake_reservoir,reservoir_selection}.yaml, m12_reservoir/{intake,need,levels,candidates,preliminary}.py, data/demo/nouveau_reservoir.yaml (synthetic, all DEMO), tests/test_m12_preliminary.py (new); config.py, m12_reservoir/__init__.py
- Intake: 34 questions in 6 groups (data only); answers {value, origin, source}; out-of-range refused with every problem listed; missing = DEMO default listed « hypothèse retenue ».
- Demo input: 900 inh. -> 1477 at 25 y, peak day 276.5 m3/d, supply 20 h from 23 h (outside STEG peak); regulation 69.1 + fire 30 = 99.1 -> 100 m3, 1 tank; min volume 30.9 m3 (fire never used); radier 105 + 10 + 5 = 120.0 m, ground 100 m -> 20.0 m: elevated. Feasible: shaft (= `demo` design), columns 4/6/8 vertical or 1:10; ground and semi-buried not feasible (site 20 / 22 m too low). Chaâmba critical node 18, losses 11.03 m.
- OPEN: type-rule thresholds DEMO (classes, footprints, tower limits 40 / 25 m, groundwater margin 0.5 m); real supply regime (owner); high groundwater refuses semi-buried although N2 can design against uplift.

## N5: cost model
- Status: GREEN (0 fix attempts; sub-agent stopped once by the usage limit, resumed) | Tests: 908 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m; demo M8.COST unchanged
- Files: m12_reservoir/cost.py, tests/test_m12_cost.py (new); config/costs.yaml (new `reservoir:` block only, existing prices untouched), serialize.py (NOT_IN_TANK_STUDY: M12 prices kept out of the demo DEMO list, reviewed), m12_reservoir/__init__.py
- `cost.run(design, durability)` (M12.COST.*, M12.LCC.*, note 11.9) reuses m8.quantities / cost / steel_ratios; `run_project(p)` = design -> M1 -> durability -> cost (N6 baseline). Life-cycle 30 y, discount 0 (simple sum), all DEMO.
- 100 m3, same DEMO prices (TND, first / life-cycle): demo shaft 20 m 160,628 / 220,600; columns ×6 128,084 / 182,261; ground 55,723 / 95,729; semi-buried 60,205 / 100,346.
- OPEN: real BPU + height surcharge for elevated work (not in yet: favours nothing explicitly but elevated types are under-priced); columns steel 46.7 kg/m3 (< 1 %) and bottom slabs 265-279 kg/m3 to review before ranking; life-cycle settings to confirm.

## N6: variants + optimiser + sensitivity + CLI
- Status: GREEN (0 fix attempts) | Tests: 924 passed | Validation: PASS, 0 exact RED; ref_08 10 OK, 3 grey (optimiser_properties 4/4 green) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | nouveau-reservoir: exit 0 (241 s cold, 55 s from cache)
- Files: config/optimiser.yaml, m12_reservoir/{optimise,optimise_outputs}.py, tests/test_m12_optimise.py (new); design_loop (verify_structure, final_dimensions; existing paths untouched), __main__.py (`nouveau-reservoir`), validation_registry, config.py
- Demo input: 256 variants (shaft 215 = LHS 160/1296 + refinement; columns 41 = LHS 24/2304 + refinement), 154 compliant, 102 rejected (cover water 74, cover foundation 17, cover other 9, bracing 2). Compliant = loop converged + every engine and durability check passes.
- Best: 6 vertical columns, ring raft, columns 0.40 m, Hw/D 0.7, C25/FeE400: first 117,537 / life-cycle 171,243 TND vs demo design 160,628 / 220,600 (−22.4 % LCC). Cheapest compliant shaft 156,145 / 211,010. The demo design itself is rejected by the M12 cover-water check (HA25). Pareto 10 variants.
- Sensitivity: soil −25 % -> raft too small on the 3 finalists (redesign +2 to +3 %); ag +0.05 g -> finalist 1 fails (+3.8 %); wind +20 % pass; prices ±20 % -> ±20 %.
- Speed: shaft 3.91 variants/s (target 10/s NOT reached: M5 M_Rd bisection ~0.6 s, PyNite ~0.4 s per variant), columns 0.29/s, 1.31/s overall on 10 processes. No shortcut taken.
- OPEN: Pareto margin ≈ 0 for M_Rd-sized designs; robustness of the winner to soil / ag; cover rule decides most rejections; PyNite modal RuntimeWarning on some column variants. Display: cached run prints « 0.00 variantes/s » (to fix in N10).

## N7 real Ollama test
- Date 2026-12-07, local Ollama http://localhost:11434 (installed: deepseek-coder:6.7b, qwen2.5-coder:7b, llama3:latest, mistral:latest, llama2:latest; gemma4:12b and qwen3.5:4b not installed). Data: demo results outputs/nouveau-reservoir-nouveau-reservoir/results.json + data/demo/nouveau_reservoir.yaml. Script outside pytest (scratchpad), provider forced to ollama. CPU only.
- Sentences: S1 « Le village compte 1 200 habitants aujourd'hui ; horizon du projet 25 ans. » S2 « La cote du point critique est de 112 m et la pression minimale de 1,5 bar. » S3 « Le sol a une contrainte admissible de 1,8 bar et la nappe est à 3 m de profondeur. » P = paragraph « justification » through the NUMBER GUARD.
- First run (llama3, cold start): S1 62.7 s. DEFECT FOUND: in JSON mode llama3 fills every field of the schema (0 for numbers, CRDA / classe A / faible / « - » for choices and texts). The numbers were already refused (not in the answer or out of range) but invented choices / texts passed. Fixed: a model value is kept only if the answer holds it (number written, choice value / label / rules words, text found); the others are ignored with one warning. Test added (test_model_values_are_checked, test_one_letter_choice_needs_the_rules).
- After the fix:

| model | answer | time (s) | JSON valid | values right | guard |
|---|---|---|---|---|---|
| llama3 | S1 | 49.6 | yes | yes (1200 hab, 25 ans); 27 filled fields ignored | - |
| llama3 | S2 | 8.3 | yes | yes (112 m, 150 kPa) | - |
| llama3 | S3 | 16.6 | yes | partly: 180 kPa, nappe 3 m missed | - |
| llama3 | P | 22.8 | yes | - | accepted, nothing rejected (171243, 1166, 220600 TND) |
| mistral | S1 | 73.1 | yes | yes | - |
| mistral | S2 | 63.5 | yes | yes | - |
| mistral | S3 | 66.8 | yes | yes (180 kPa, 3 m) | - |
| mistral | P | 24.3 | yes | - | accepted, nothing rejected (171 243, 1 166 TND) |

- Decision: keep **llama3** in config/ai.yaml: no answer above 60 s once loaded (only the cold start, 62.7 s), JSON valid 4/4. mistral is more exact (3/3) but above 60 s on every extraction. The guard rejected no number of either paragraph in the real run (rejection proven with mocks and ref_08).
- Gemini: no GEMINI_API_KEY on this PC (environment and user level): no real Gemini test.

## N7: free AI assistant
- Status: GREEN (0 fix attempts) | Tests: 1008 passed (3 min 40 s with no model loaded) | Validation: PASS, 0 exact RED; ref_08 100 % (12 OK, 1 info note), PENDING_REFS emptied | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | nouveau-reservoir: exit 0, results unchanged (154 / 256 compliant, best 117,537 / 171,243 TND)
- Files: assistant.py, llm_guard.py, tests/test_assistant.py (new); ai_layer.py (ask(), Ollama model choice from /api/tags with preference order and exclusions, answered_by, model), api.py (/api/assistant/{status,questions,intake,explain,review,chat}; /api/describe + model, answered_by), m12_reservoir/intake.py (check_answer), validation_registry (llm_number_guard), config/{ai,ui_fr}.yaml, README.md; tests: conftest (model list blocked), test_ai_layer (extended, reviewed), test_references
- Defect found by the real run and fixed: llama3 in JSON mode filled every question (invented choices / texts); a model value is now kept only if the user's answer contains it.
- Ollama (real, CPU): llama3 kept: S1 49.6 s (cold), S2 8.3 s, S3 16.6 s (missed « nappe 3 m »), paragraph 22.8 s, JSON valid 4/4, guard rejected nothing. mistral tried: more accurate, but 63-73 s per extraction (> 60 s). Gemini: no key, no real test.
- OPEN: let rules fill fields the model left empty; guard accepts a number with a unit if it equals a unitless value; first answer ~50-60 s on CPU (Studio needs a waiting state).

## N8: justification file
- Status: GREEN (0 fix attempts) | Tests: 1024 passed | Validation: PASS, 0 exact RED; ref_08 100 % | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m (demo DXF unchanged) | nouveau-reservoir: exit 0, results unchanged
- Files: config/reservoir_outputs.yaml, m12_reservoir/report_{bundle,note,workbook,drawing}.py, tests/test_m12_report.py (new); config.py, optimise_outputs.py, __main__.py (`--ia`), m7_drawing.py (container(), water() extracted, same entity order), assistant.py + ai.yaml (template_none: crash when no variant compliant), tests/test_m12_optimise.py (extended)
- Outputs: note_reservoir.docx 98 Ko (6 chapters + 1124 steps), annexes_reservoir.xlsx 52 Ko (7 sheets, formulas, DEMO prices), plan_variante.dxf 64 Ko (audit 0), fiche_revue.docx 39 Ko. CLI paragraphs = rules by default; `--ia` = configured provider through the number guard, labelled with provider · model.
- OPEN: review sheet « 1 page » checked by size only, not in Word; DXF not opened in AutoCAD, no rebar on columns / ground drawings; optimiser cache key hashes all engine source: any code edit = ~4 min cold run.

## N9: Studio « Nouveau réservoir »
- Status: GREEN (0 fix attempts; sub-agent stopped once by the usage limit, resumed; its work reviewed) | Tests: 1052 passed | Validation: PASS, 0 exact RED; ref_08 100 % | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | nouveau-reservoir: exit 0, results unchanged
- Files: m12_reservoir/studio.py, studio/js/views/nr*.js (10 views + nrstudy, nrassistant), studio/js/viz/reservoir3d.js, tests/test_m12_studio.py (new); api.py, config/ui_fr.yaml (`reservoir`), studio/js/{api,app,inspector,state,views/presentation}.js, app.css; tests/test_m11_studio.py (scene counts 23 -> 28, 300 -> 360 s: same strictness, accepted by the orchestrator)
- Routes: GET /api/reservoir, /api/reservoir/{name}/study (cached), /files/{file}, /preview/{file}; GET/POST /api/reservoir/run (« Relancer »: explicit JSON POST only, one run at a time, CLI in a separate process, no shell).
- Assistant panel on every view: « Répondu par <provider · model> », notice when rules replaced the model, waiting state « Le modèle local peut prendre jusqu'à 1 min ». Texts shown without a click come from the rules; a model is asked only on a click. Presentation chapter 5 scenes = 60 s, never calls a model.
- Seen in headless Edge (own server, port 8779, stopped): Besoin & niveaux, Variantes (Pareto), Variante retenue (3D 6 columns, rings, ring raft), Sensibilité, Revue, Livrables, Questions. Not seen: rotation, 3D clicks, Assistant answers in the browser, Presentation run. The server on 8765 (PID 21856) was not started by this run: left alone.
- OPEN: « Relancer » never run for real from the Studio (~5 min); 3D only for the first variant; one hand-run llama3 intake took 80 s and read « sol à 2 bars » as soil AND minimum pressure (range-checked, not question-checked).

## N10: review and report
- Status: GREEN (0 fix attempts) | Tests: 1057 passed (48 min: optimiser cache cold after the edits) | Validation: PASS, 0 exact RED; ref_08 12 OK + 1 info | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | nouveau-reservoir: exit 0, results unchanged (256 / 154 compliant, best 117,537 / 171,243 TND), 258.7 s cold, 56.8 s cached | etude-aep Chaâmba: exit 0, 13 / 127 checks not satisfied (unchanged)
- Files: docs/RUN_REPORT_V7.md (new), __main__.py (`_speed_lines`), llm_guard.py, assistant.py (`_support`, `_shared_numbers`, revue key marge_min_pct), config/ai.yaml (guard comment, intake `shared`, revue template), tests/test_assistant.py, tests/test_m12_optimise.py
- Defects fixed (failing-first tests): cached run printed « 0.00 variantes/s »; guard accepted « 256 m » / « 74 TND » equal to unitless counts, and read « 154 m3 » as unitless (m3 / m2 were masked); intake gave one written number to two questions (« sol à 2 bars »).
- Recomputed outside the engine (numpy script): Pn 1477, V_reg 69.124, V 100 m3, radier 120.0 m, column N/6 421.49 (ELS) / 570.40 kN (ELU) FULL, ring raft 127.52 / 172.43 kPa, Σ q × p 108,830.41 + 8 % = 117,536.85 TND, LCC 171,243.36: equal (max 0.0001 %).
- Speed: shaft 4.28 /s, columns 0.27 /s (target 10 /s not reached). Studio API on own port 8781 (stopped): /api/reservoir 200, /study 200 (805 Ko), /api/assistant/status 200 « ollama · llama3 »; port 8765 (other process) not touched.
- OPEN: no loader / test for data/real/reservoirs/ yet; number without unit matches any value; cover rule decides 100 of 102 rejections.
V7 FINISHED: N1-N10 GREEN.

# V8 « Réseau depuis la carte » (docs/NEXT_STEPS_V8.md, spec_M13_reseau_carte.md)

## PHASE 0: setup
- Status: GREEN (0 fix attempts) | Tests: 1057 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged (ref_07 225 OK, ref_08 12 OK); ref_09 0/27 (all NOT IMPLEMENTED) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m (unchanged)
- The pack folder is `-pack-v8/` (not `_pack_v8`); both names gitignored. Copied: spec_M13_reseau_carte.md, V8_IDEE_4_APPLICATIONS.md, NEXT_STEPS_V8.md -> docs/; ref_09 -> tests/reference/.
- Privacy: git tracks only the 7 data/real/chaamba files; pl_pdf, profiles, zaghdoud stay ignored.
- tests/test_references.py: PENDING_REFS = {ref_09_reseau_carte} (grey only). STEP R10 MUST EMPTY IT.
- Ollama: running. Installed: deepseek-coder:6.7b, qwen2.5-coder:7b, llama3, mistral, llama2. gemma4:12b and qwen3.5:4b not installed -> model stays **llama3** (coder excluded, no :cloud). config/ai.yaml unchanged.

## Test speed (owner request, 2026-12-08; no test removed or skipped, no limit changed)
- pytest-xdist 3.8.0 (dev dependency in pyproject). Markers registered in pyproject: `slow` (116 tests: modules test_m12_durability / columns / report / cost, test_review, test_outputs; the six ref_07 full-validation tests, test_app validation report, test_api validation, m11 cp1252 CLI, m12 same-seed + CLI smoke, m10 batch errors) and `timing` (7 tests asserting a wall-clock limit: they failed under parallel load, demo 11.4 s > 10 s, so they run without -n).
- Timings (12 logical cores, optimiser cache warm):
  - full suite serial (before): 1057 passed in 265 s (V7 N10 cold cache: 48 min)
  - full suite parallel (after): `pytest -n auto -q -m "not timing"` 1050 passed in 174 s + `pytest -q -m timing` 7 passed in 19 s = about 193 s
  - fast check R1-R9: `pytest -n auto -q -m "not slow and not timing"` 934 passed in 75 s + timing 19 s = about 94 s
- Rule R1-R9: fast check + tests of the module touched + validate + step commands. Full suite (slow included) at R10 and before the final push.

## R1: data model
- Status: GREEN (0 fix attempts) | Fast tests: 950 passed (68 s) + timing 7 passed | test_m13_model + test_config: 53 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged; ref_09 27 NOT IMPLEMENTED (pending) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Files: m13_reseau/{__init__,model}.py, config/network_design.yaml (all DEMO, commented), m10_reseau/geo.py (`from_wgs84`, reverse of `to_wgs84`, same EPSG:1130 path, < 1 mm round trip), config.py (MAP_NETWORK_CONFIG_NAMES kept out of the tank Studio DEMO list), tests/test_m13_model.py (15 tests), tests/test_config.py
- Decisions: frozen pydantic models, every edit returns a new Project; Sourced values (user / survey / dem / import / demo + `calc` for engine values); append-only history with caller-given `at` (deterministic); ids node-1 / pipe-1, names N1 / P1 from config prefixes; Di from M10 pipes.select (steps M10.PIPE.*, deduplicated); L_geom = step M13.PIPE.<id>.L_geom, study length overrides and is flagged; DE / PN only through set_pipe_section; `local=True` for INP without CRS.
- Hand values: 3-4-5 pipe 500 m, corner 700 m, 0.01° lat at 36° N 1109.1 m (22391 and 22332); Di DE110 PN10 96.8 mm, DE90 PN16 73.6 mm, DE160 PN16 130.8 mm.
- Note: any new file under src empties the optimiser cache: the next full suite (R10) will be long.

## R2: imports / exports
- Status: GREEN (0 fix attempts) | Fast tests: 973 passed (69 s) + timing 7 passed | test_m13_io + model: 38 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged; ref_09 4 OK (inp_round_trip same_results + coordinates_kept on Net1 / Net3: head and x, y differences 0, all ids kept; valve_properties_in_inp; reuse_existing_data), 23 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Files: m13_reseau/{io_inp,io_gis,pains}.py, model.py (`ends` for valve / pump nodes, `Project.epanet`, PBV / GPV), m10_reseau/geo.py (epsg_of_wkt / wkt_of_epsg), validation_registry.py (2 adapters), config/network_design.yaml (`exchange` block), pyproject (pyshp >=2.3,<3), tests/test_m13_io.py (23 tests, synthetic files only)
- Decisions: model ids stay node-<n> / pipe-<n>, INP id = name (EPANET allows a node and a link with the same id); valves / pumps = device nodes at mid-point with `ends`; settings in kPa via gamma_w of materials.yaml (as m1b); non-model INP sections kept in Project.epanet, model values win on export; GIS line ends attach by name, else within the 0.5 m snap tolerance, else a new junction; own WKB reader / writer (no shapely); pyshp 3.1 left the .dbf open -> pinned < 3.
- OPEN: pyshp (like pyproj) not yet in CLAUDE.md allowed libraries (owner); DXF round trip loses pipe names (no attributes on polylines); source / BC / isolation valve / drawn valve not exportable to INP before R6 (French error); KML colours need R6.

## R3: topology checks + automatic names
- Status: GREEN (0 fix attempts) | Fast tests: 993 passed (85 s) + timing 8 passed (new: 500 pipes) | test_m13_topology + io + model: 59 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged; ref_09 12 OK (+ topology_checks x6, auto_naming_500_pipes, units_explicit), 15 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Files: m13_reseau/{topology,naming,units}.py, pains.py, model.py (history action `delete`), validation_registry.py (m13_topology_adapter), config/network_design.yaml (`topology`, `units` blocks, DEMO), tests/test_m13_topology.py (21 tests), tests/test_m13_io.py (one line: the "still grey" assertion moved from units_explicit, now implemented, to the R4 item dem_elevation_extraction; not weakened)
- 500 pipes / 501 nodes: checks 0.06 s, renumbering 0.02 s (limit 1 s).
- Decisions: 16 checks of spec §5, each a traced check M13.TOPO.<code>.<ids> with French message, fix suggestion, optional auto-fix (merge_nodes, split_pipe, delete_pipe, delete_node, apply_fix; pure, history recorded). Nodes < 0.01 m apart = duplicate (failure), < 0.5 m = dangling end (warning, merge fix). Names: flow order from the nearest source / reservoir / tank, biggest branch first, ties by lowest id; pipe Pk feeds N(k+1) in a tree; zone prefix H -> H1 / PH1; kept names respected. Units rule: zone sum vs declared demand at a ratio of two flow units (3.6, 1000, 86.4, 24) within 2 % -> failure.
- OPEN: units check only for zones with a declared demand; pixel tolerance with R9; severities of missing_de_pn (warning) / missing_elevation (failure) to confirm; add_pipe reloads the catalogue (500-pipe build 2.2 s).

## R4: elevations
- Status: GREEN (0 fix attempts) | Fast tests: 1004 passed (76 s) + timing 9 passed (new: 500-pipe DEM) | test_m13_elevation + topology + io + model + test_m11_elevation: 89 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged (ref_07 225 OK); ref_09 13 OK (+ dem_elevation_extraction), 14 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Files: m13_reseau/elevation.py, m11_etude_aep/elevation.py (bilinear / nearest read moved to one shared function, BILINEAR_FORMULA; M11 output unchanged), model.py (optional Point.z on interior vertices), topology.py (elevation_jump on consecutive vertices), pains.py, validation_registry.py, config/network_design.yaml (`dem` block, DEMO), .gitignore (data/dem/), tests/test_m13_elevation.py (12 tests), tests/test_m13_io.py (one line: dem_elevation_extraction now asserted green)
- Decisions: priority survey > user / import > DEM > interpolated > DEMO (ranks in config), a lower source never replaces a higher one; outside-grid / no-data nodes reported by name and left empty (missing_elevation catches them); dem_mismatch warning > 10 m (DEMO); local AAIGrid in data/dem/ (WGS 84 or project metres, detected), GeoTIFF only with tifffile else French message; OpenTopography through M11 code, only with allow_fetch=True, key never returned / logged / written (tested with a fake key); profile every 10 m + pipe end, pipe line = ground - cover -> M10 Profile « profil issu du MNT – à remplacer par le levé ».
- OPEN (engineer): M10 level_reference = axis, so D/2 is not subtracted; drawn vertices not forced into the samples; GeoTIFF reader untested (tifffile absent); 10 m threshold and priority ranks DEMO.

## R5: demand
- Note: the first R5 sub-agent stopped on the usage limit before writing any file (tree clean); restarted with the same step text.
- Status: GREEN (0 fix attempts) | Fast tests: 1019 passed (86 s) + timing 9 passed | test_m13_demand + m11_demand + m13_model: 44 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged (ref_07 225 OK); ref_09 18 OK (+ distributed_demand x5), 9 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Files: m13_reseau/demand.py, m11_etude_aep/demand.py (domestic_need, mean_day, peak_day moved from lambdas to named functions, step outputs identical), validation_registry.py (m13_demand_along_pipes_adapter), config/network_design.yaml (`demand` block, DEMO), tests/test_m13_demand.py (15 tests)
- Decisions: point demand user > typed on node > DEMO (standpipe 0.5, connection 0.05, potence 2.0 L/s; potences passed as node ids, no node type); zones: declared demand, else population x dotation through M11 (losses, Kj of etude_aep.yaml), split by half connected length (default) or equally, own ray-casting point-in-polygon; along pipes: q = Q / ΣL, half to each end, share of a no-demand end (source, reservoir, tank, bc, valve, pump, air valve, drain) to the other end, pipes between two such nodes out of ΣL (ΣD = Q exact); from M11: nodes.csv demands per case; peak 1 / static 0.01 from project.yaml design_rules else config; stored in m3/s with source + history, L/s for display; steps M13.DEM.*.
- OPEN: no hourly peak coefficient (M11 has peak-day only); DEMO dotation 50 L/hab/d, connection 0.05, potence 2.0 L/s to confirm; static case returned, not stored.

## R6: calculation
- Status: GREEN (0 fix attempts by the orchestrator; the sub-agent fixed its own adapter bug, 3 reds, before handing back) | Fast tests: 1037 passed (82 s) + timing 10 passed (new: 500 pipes steady) | test_m13_calc + m1b_epanet + m11_network (not slow): 55 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged (item by item vs HEAD except ref_04 runtime_s wall clock); ref_09 22 OK (+ chaamba_round_trip x2, negative_pressure_flagged, non_convergence_reported), 5 grey | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Chaâmba through M13 vs ref_07: max pressure difference 0.101 m (node 29, peak, 27.759 vs 27.86 m; limit 0.15 m); no nodes_xy.csv -> synthetic plan, study lengths kept and flagged (3 pipes longer on the plan); EPANET vs M11 tree solver at 1.85: 5.8e-5 m. 500 pipes run_case 0.38 s (limit 2 s).
- Files: m13_reseau/{calc,rebuild}.py, m1b_epanet.py (runner also returns the EPANET report text; hourly pattern = shared helper hourly_multipliers; same behaviour), io_inp.py (source -> fixed-head reservoir; drawn valve / pump / BC -> two junctions + device, BC = PRV at overflow level, isolation = TCV, check = 1 m pipe CV), io_gis.py (KML node colours), pains.py, validation_registry.py, config/network_design.yaml (`calc` block, DEMO), tests/test_m13_calc.py (19 tests)
- Decisions: EPANET runs the INP export of the project; exponent 1.85 through an equivalent C per pipe from the M10 HW formula (exact on a tree, iterated on loops, traced); tree -> M11 solver cross-check; Darcy, PDA, leakage from config; 24 h = demands x M1 hourly pattern, pump-to-tank rules of M11 (STEG peak, full-tank stop); EPANET report -> French alerts; negative pressure flagged per node with value (kept in results); failed run = invalid, no values, no KML colours. Adapter accepts the descriptive empty keys of ref_09 `from: data/real/chaamba (...)`.
- OPEN: 24 h runs EPANET 1.852 (equivalent C only for steady cases); rural pattern DEMO, M11 night window / day top-up not modelled; DEMO PDA 0 / 100 kPa, leakage 2e-5, pump restart 0.5 m, CV pipe 1 m; source level = absolute; drawn device needs one pipe in and one out in flow direction; minor losses folded into the equivalent C.

## R7: automatic design
- Status: GREEN (0 fix attempts) | Fast tests: 1057 passed (86 s) + timing 11 passed (new: 500-pipe design 7.4 s in the test, 4.8 s alone; limit 30 s) | test_m13_design + calc: 40 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged; ref_09 26 OK (+ economic_diameter 90 / 74 / 74 / null), 1 grey (simple_install, R9) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m
- Files: m13_reseau/design.py, validation_registry.py (m13_reseau.economic_diameter adapter), config/network_design.yaml (`design_auto` block, DEMO), tests/test_m13_design.py (21 tests)
- Reused: M10 gradient_hazen_williams, velocity, pipes.select, mass_per_metre, hydraulics.run (static envelope for PN), BC / reducer options, slope_blocks, equipment, water hammer; M11 quantities.trench / line / appurtenances (cost per metre = M11 total exactly); M12 Variant / VariantResult, latin_hypercube, neighbours, rank, pareto_front, first_reason.
- Decisions: economic DN = smallest with J <= J_max and V_min <= V <= V_max, else no DN + best candidate + French reason; EPANET loop until no DN changes (small tree: 2 passes); low pressure -> upsize the upstream pipe that saves most head, checked by the next run; cost-optimal option varies the governing pipes only, compliant designs only, ranked, not adopted automatically (apply_option); PN from the static envelope per profile; BC / reducer proposals with chainage, x, y, level; every choice a M13.DESIGN.* step with its French reason.
- OPEN (DEMO / engineer): V < V_min = remark only; M10 per-pipe checks with 0 % singular losses; PN16 shrinks Di -> one more pass; reducer setting vs peak pressures; cavitation fails on rising mains with instantaneous closure (as in M10); all `design_auto` values.

## R8: outputs + CLI + demo village
- Note: the R8 sub-agent stopped on the usage limit after writing demo_village.py; resumed (same agent) and finished.
- Status: GREEN (0 fix attempts) | Fast tests: 1074 passed in 4 of 5 runs (96-182 s); see FLAKY below | timing 11 passed | test_m13_outputs + design: 37 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged; ref_09 26 OK, 1 grey (simple_install, R9) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | reseau-carte data/demo/reseau_carte_demo.json: exit 0, 5.1 s, all files written
- Demo village (synthetic, DEMO values, EPSG 22391 fictitious place): 25 nodes (16 junctions, 1 borehole with surface bâche + pump SP1, 1 tank, 6 standpipes), 30 pipes, 6803 m. DE before: 63 x 25, 90 x 5 -> after: 63 x 23, 75 x 2, 110 x 2, 125 x 3 (7 upsized). PN 10 x 30. 2 ventouses, 1 vidange, 2 pressure reducers (hamlet). Cost DEMO 180 876 TND. Peak 18.49-62.44 m, static 20.50-71.50 m; peak / static / 24 h valid. 265 checks, 5 not satisfied: P3 cavitation (DEMO instantaneous closure) and P_MAX at H1, H2, BF5, BF6 (static > 60 m; reducers proposed but not in the recalculation).
- Files: m13_reseau/{outputs,report,demo_village}.py, __main__.py (`reseau-carte <file> [--out]`, exit 0 ran / 1 unreadable or stopped / 2 missing), config/reseau_carte_outputs.yaml (registered in MAP_NETWORK_CONFIG_NAMES), config.py, data/demo/reseau_carte_demo.json (generated, test checks regeneration), tests/test_m13_outputs.py (16 tests). Outputs: note_APD.docx, annexes.xlsx, synoptique.dxf (HYDRA_EPSG header), profils/<pipe>.dxf (M10), reseau_dynamique.inp, reseau_statique.inp, reseau.kml, reseau.geojson, results.json, trace.json.
- FLAKY (not R8 code): run 1 had 1 failure (name lost), run 5 (machine overloaded, 447 s) had 5 failures + 28 errors, all Studio server tests (test_api, test_m11_studio, test_m11_studio_study, test_m12_studio) whose local server did not start within the 20 s wait; no M13 test. Runs 2, 3, 4 green. To watch at R10 (server start wait is a timing assertion under -n auto).
- OPEN: KML re-import loses vertex elevations (design differs slightly); profile DXFs drawn with M10 Colebrook settings, checks are Hazen-Williams (said in the note); reducers not modelled in the recalculation.

## R9: Studio group « Réseau depuis la carte »
- Status: GREEN (0 fix attempts by the orchestrator; the sub-agent fixed its own red: test_engine_never_uses_the_llm caught m13_reseau/studio.py importing RULES from ai_layer -> now via the M12 assistant module; plus reruns for the known 20 s server-start timeout under load) | Fast tests: 1096 passed (111 s, first run) + timing 11 passed | m13 / m12 / m11 Studio tests: 76 passed | Validation: PASS, 0 exact RED; ref_01-08 unchanged; ref_09 27/27 OK (PENDING_REFS still lists it: R10 empties it) | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | reseau-carte: exit 0, unchanged (DE after 63 x 23, 75 x 2, 110 x 2, 125 x 3; 180 876 TND; 5 / 265 not satisfied)
- Files: m13_reseau/{edit,studio}.py (pure editor ops with steps: draw / place / move / split / delete / set; affine_fit 2-4 control points with RMS check; server Workspace with undo / redo depth 50, view contracts, assistant: fixes only as fix-<i> of current findings, else 409), api.py (/api/carte/* JSON routes, foreign host refused), calc.py (result_limits, node_class, pipe_class), outputs.py (prepare, profile_bundle), pains.py (simple_install), validation_registry.py, config network_design.yaml (snap.split_on_pipe, plan.residual_warn_m 2.0 DEMO, editor.undo_depth), ai.yaml (assistant.carte), ui_fr.yaml (carte), studio/js viz/netedit.js, views/rcstudy.js, views/rcviews.js, api.js, app.js (10 routes), presentation.js (5 scenes = 60 s), app.css, README « Simple install » (5 lines), tests/test_m13_studio.py (22 tests), test_m11_studio.py / test_m12_studio.py (scene count 28 -> 33, total + 60 s, next chapter reseau-carte; « La validation » still last).
- Decisions: own SVG map in Web Mercator instead of Leaflet (offline, native SVG matrix for the scanned plan); snap in px on the client, in m on the server; every edit on the server copy, results cached by revision; tiles / OpenTopography only after a click, key never returned; Assistant: rules texts without click, model on click through the M12 number guard, provider · model shown.
- Seen in headless Edge (own port 8791, stopped): the 10 views with engine values (Carte 25 nodes / 30 pipes / 6 803 m, Calcul classes 10 / 60 m and 0.30-1.50 m/s, Dimensionnement 3 iterations 180 876 TND, Profils P1, Équipements & PN, Livrables + Assistant). Not seen: 24 h slider, drawing clicks, plan calibration, tiles (API tests only).
- OPEN: 20 s server-start fixture flaky under load (new fixture uses the same pattern); labels crowded fully zoomed out; « Étiquettes » checkbox CSS fix not re-seen; residual_warn_m DEMO.

## R10: review and report
- Status: GREEN (0 fix attempts) | Tests: full `-n auto -m "not timing"` 1212 passed (148.7 s) + timing 11 passed (33.4 s) = 1223; fast check 1096 passed (93.5 s); serial full 1212 passed (327.4 s, xdist 2.2x faster) | Validation: PASS, 0 exact RED; ref_01-08 unchanged vs PHASE 0 (ref_07 225 OK, ref_08 12 OK); ref_09 27/27 OK, PENDING_REFS emptied | Demo: 1147 steps, 119 checks, 0 fail, raft 8.45 m | reseau-carte: exit 0, 5.0 s, unchanged (DE after 63 x 23, 75 x 2, 110 x 2, 125 x 3; PN 10 x 30; 180 876 TND; 5 / 265 not satisfied) | etude-aep Chaâmba: exit 0, 13 / 127 not satisfied (unchanged) | nouveau-reservoir: exit 0, 232.3 s cold (256 computed, 0 cached), results unchanged (154 / 256 compliant, best 117 537 / 171 243 TND)
- Files: docs/RUN_REPORT_V8.md (new), tests/test_references.py (PENDING_REFS = set(), « V8: emptied in step R10 (every ref_09 item has its adapter) »: stricter), docs/PROGRESS.md, docs/RUN_LOG.md. No engine, config, reference or data file changed.
- Defects fixed: none found. The Studio server-start tests (20 s wait) passed in the full parallel run, so no change was made to them (still an open point when the PC is overloaded).
- Chaâmba through M13 vs ref_07: 0.1014 m max (node 29, peak, 27.759 vs 27.86 m; limit 0.15 m), as R6.
- 500 pipes (pains.network_500, alone): checks 0.074 s, renumber 0.016 s, DEM nodes 0.13 s, DEM profiles 0.19 s, EPANET steady 0.50 s, diameter design 4.9 s (spec §10: < 1 / < 2 / < 30 s, met); design.design 12.2 s without / 46.9 s with the optimiser; whole reseau-carte chain + files 101.8 s (about half writing 500 profile DXFs and a note of 29 589 steps).
- Recomputed outside the engine (numpy / yaml / openpyxl, scratchpad): zone flow 1.24783 L/s, W 3912.60 m, G12 demand, total 4.84783 L/s, HW head loss P2 / P3 / P4 / P5 (+0.003 %, EPANET float32), velocities, PN of P2 (786 kPa -> PN 10), length / mass / excavation of the 4 DE classes, cost 180 875.51 TND (config prices and the 23 rows of annexes.xlsx): equal. Reading point: BF1 lies exactly on the zone Z1 edge and is counted inside (engine rule « un point sur un bord est dedans »).
- Studio API on own port 8797 (stopped, nothing left listening): /api/carte/demo, /api/carte, /checks, /calc, /design (1.90 s), /outputs, /api/assistant/status, / all 200. Other python processes not touched.
V8 FINISHED: R1-R10 GREEN.

# RUN_LOG V9

## PHASE 0 (2026-12-10)
- Pack folder: -pack-v9 (gitignored with _pack_v9).
- Tesseract: NOT FOUND (tesseract not on PATH, no C:\Program Files\Tesseract-OCR). Tests marked "ocr" skip with a reason.
- data/real/guattar/PROFIL_ABD_FINAL.pdf: NOT PRESENT (only PL1_1.pdf, PL1_2.pdf). Private ref_10b tests skip with a reason.
- validation.py: status "shape" accepted (shown like info) because ref_10 uses it.
- ref_10 / ref_10b put in PENDING_REFS until P8.

## P1: model + simple readers (2026-12-10)
- Status: GREEN | Tests: full `-n auto -m "not slow and not timing"` 1134 passed (186 s) on the final run; 25 new tests tests/test_m14_{repair,title_join,readers}.py. validate PASS: ref_10 9 green (reading_repair x4, sheet_join x2, title_parsing x3), 17 grey (depth / redesign / flat_stretch / units, P3-P8), ref_10b 21 grey (private); 0 exact RED.
- Files: src/hydra_etudes/m14_profil/{model,title,repair,join_sheets,writer}.py, readers/{base,table,pdf_text,__init__}.py; config/profile_import.yaml (new, DEMO; PROFILE_IMPORT_CONFIG_NAMES in config.py, added to tests/test_config.py ALL_NAMES); validation_registry.py (m14_profil.repair / join_sheets / title adapters; the cases of reading_repair and title_parsing are written inside each expected item, so the adapter reads them from the ref_10 yaml, nothing duplicated).
- Decisions: statuses confirmed / repaired / review; a disagreement flags the least sure of TN / projet / ecart (projet on a tie), never corrects; after a misread abscissa the next point is checked against the rule value (no cascade); partial distance is a control, not a reported cell. Hidden digits: candidates matching "575.1?" nearest to the rule within tolerance, else review. Writer reuses pdf_import.to_csv / write_results (same columns, same meta keys) + reading_report, type; a point with an unreadable value is left out and counted in dropped. PDF text wrapper: source_box has the page only when the PDF has one page (pdf_import keeps no per-point page).
- Flaky: one full run had tests/test_references.py::test_all_implemented_exact_and_approx_items_green fail under load (not reproduced: alone 15 passed, full rerun 1134 passed). Cause not found.
- Not done (later steps): DXF / DWG / OCR readers, depth.py, redesign.py, intake.py, CLI `profil`, Studio.

## P2: DXF profile drawing + DWG (2026-12-10)
- Status: GREEN | Tests: full `-n auto -m "not slow and not timing"` 1142 passed (164 s); 8 new tests tests/test_m14_dxf_profile.py (synthetic 2-sheet DXF built with ezdxf: rotated TEXT / MTEXT, ATTRIB, nearest tick, joint P4 dropped, title, equipment, source_box, review of a misread value, plan DXF refused, DWG without converter message, mocked ODA / dwg2dxf, converter failure). validate PASS (0 exact RED), ref_10 still 9 green (rest grey until P3-P8).
- Files: src/hydra_etudes/m14_profil/readers/{dxf_profile,dwg}.py (new), readers/__init__.py (.dxf / .dwg wired, NOT_YET removed), config/profile_import.yaml (sections `dxf:` row labels / equipment words / tolerances, `dwg:` converter paths), tests/test_m14_dxf_profile.py.
- Decisions: row labels matched on letters only (config regex); tables = stacks of labels sharing an x, a repeated label starts the next sheet (side-by-side sheets: x gap > table_x_tol_heights); column = nearest vertical tick overlapping the table rows (ticks with no value dropped; no tick: columns from the first row read); equipment words above the table go to the nearest column of the closest table; a DXF without row labels (a plan) is refused in French and points to import-dxf; DWG converter run as a separate program only when its path exists, else the export message.
- Not done: separator-style ticks (cell borders instead of point ticks) are read by nearest tick, to check on a real drawing; DWG converter never run for real (none installed); no real profile DXF available.

- Orchestrator note (P2): one transient xdist "different tests collected" error seen once while another process was writing files; 2 clean full reruns = 1142 passed.

## P3: OCR reader of PDFs without text (2026-12-10)
- Status: GREEN (mocked OCR) | Files: src/hydra_etudes/m14_profil/readers/ocr.py (new), readers/__init__.py (PDF with no text layer -> `read_pdf_ocr`), config/profile_import.yaml (`ocr:` section), pyproject.toml (marker `ocr`), tests/test_m14_ocr.py, tests/test_m14_ocr_logic.py. pypdfium2 5.15, pytesseract, Pillow installed in .venv (extra [ocr]).
- Method as spec §2: low-dpi render only to find the grid (long horizontal lines = row borders, vertical lines >= 0.6 row high = ticks, label / values separator = first vertical line farther than 1.5 column spacings); table + 90 pt label band re-rendered at 1200 dpi in 300 pt slices; row = fuzzy match of the left cell (regex of the DXF reader, then similarity to the canonical text; one row left = elimination, flagged); each value cell inset 0.6 pt from the borders, ticks / borders erased, rotated -90, strokes touching the crop end (neighbour overlap) dropped, read alone with whitelist 0123456789.-P, psm 7; a missing last decimal becomes `?` so P1 repair gives it (repaired) or puts it in review; labels above the table (rotated blocks, fuzzy words of config) -> nearest column -> equipment; title strip below the table read line by line -> PL / sheet / DE / PN; sheets joined by P1 join; writer gives csv + meta + reading_report.
- OCR engine = function `(uint8 image, CellInfo) -> text`; Tesseract is only the default. Missing Tesseract / libs: French message (UB-Mannheim installer, C:\Program Files\Tesseract-OCR\tesseract.exe checked, apt install tesseract-ocr); imports are lazy, nothing fails without them.
- Verified for real: grid detection, 1200 dpi render, crop geometry and rotation (ink aspect check), edge-stroke dropping (overlapped cell crop checked by eye), title segmentation (frame erased), whole pipeline on a generated stroke PDF (2 pages, 6 points, joint P4 dropped, hidden digit repaired by TN - ecart, 2 equipment, DE160 PN20 PL1, written files).
- MOCKED / NOT TESTED: the OCR engine in tests is a fake fed from the truth. Real-Tesseract accuracy is untested on this machine (Tesseract absent): tests (b) real Tesseract on the generated PDF and (c) private ref_10b reading are written and skipped with a reason. Accuracy on PROFIL_ABD_FINAL.pdf (not present) is therefore UNKNOWN; the layout assumptions (text beside the tick, label cells horizontal, ticks >= 0.6 row high, title strip below the table) come from the spec and the DXF case, not from the real drawing, and will need tuning in config `ocr:`.

## P4: depth and slope review (2026-12-10)
- Status: GREEN | Files: config/profile_rules.yaml (new, DEMO, in PROFILE_IMPORT_CONFIG_NAMES, tests/test_config.py), src/hydra_etudes/m14_profil/depth.py (new), validation_registry.py (adapter `m14_profil.depth`), tests/test_m14_depth.py (17 tests, hand values: mound area 190 m2 / 114 m3 / 1368 TND, mean depth 2.15 m, flat stretch, classes, gravity, extrema, steps).
- depth.review(pk, tn, projet, pipe_type, numbers, DE_mm) -> (DepthReview, steps). Reuse: M10 slope() and depth_area() (mean depth), network_costs excavation price / currency / price label. Every value = CalcStep (per-point depth + depth_min check, per-segment slope and excess area, totals, high / low points, volume, cost).
- Decisions: (1) slope judged at 2 decimals of % (config slope_decimals_pct): the PL1 segment P60-P61 is 0.3978 % shown 0.40 %, the hand reference does not flag it; (2) gravity = every segment against the falling limit (spec says only « refoulement » for rising), DEMO, in config; (3) high / low point at a level run = its first point (P2 on PL1); (4) DE above trench_width_de_max_mm: same width, French warning; (5) trench_width_m is in profile_rules (spec) AND network_costs (M10) with the same 0.60: a test checks they are equal.
- Reference quirk (yaml not touched): ref_10 numbers point lists 1-based (depth_review_mound [1,3]) but segment pairs of flat_stretch 0-based ([0,1]); the adapter returns 1-based point numbers for lists and, when the profile has no printed numbers, 0-based positions for segment pairs; with printed numbers (ref_10b) pairs are point numbers. The key name `flat_segments_below_0_20_pct` of ref_10b is read with the falling limit 0.40 (spec table, rules_used).
- Validate: PASS 0 exact RED; ref_10 16 green (+7: depth_review_mound x6, flat_stretch x1), ref_10b 8 green (private data present on this machine: points_above_2_00, count_above_1_50, mean 1.430, area 475.6, volume 285.36, flat segments, high, low), the rest grey (redesign, intake, units, reading: P5-P8).

## P5: optimised line (2026-12-10)
- Status: GREEN | Tests: full `-n auto -m "not slow and not timing"` 1190 passed, 2 skipped (109 s); 13 new tests tests/test_m14_redesign.py (hand values: mound already optimal; variant B +1 ventouse +1 vidange 109.5 m3 vs 3400 TND equipment; saves_volume 400 -> 40 m2, 216 m3, 2592 TND; falling line 260 -> 80 m2; level segment kept; keep_directions off; infeasible x2; bad input; fixed points from labels; config drives cover; M10 hydraulics re-run 3.10 -> 3.02 bar). validate PASS 0 exact RED; ref_10 24 green (+8: redesign_already_optimal optimised_projet_m + message, redesign_saves_volume x5 + hydraulic_checks_rerun), 1 not implemented (units, P6+), ref_10b 8 green + redesign_pl1 (shape, private data present).
- Files: src/hydra_etudes/m14_profil/redesign.py (new), depth.py (+ min_slope_limit, segment_excess_area, shared with review: no duplicated formula), config/profile_rules.yaml (+ `redesign:` DEMO: warn_penalty_weight, already_optimal_tol_m, variant_b_max_free_segments, fixed_equipment_words), validation_registry.py (adapter m14_profil.redesign; `same_as` resolved from the ref_10 yaml), tests/test_m14_redesign.py.
- Decisions: (1) cover bound = max(depth_min, depth_target) literally on free points: a point drawn shallower than depth_target (but >= depth_min) is deepened to depth_target; (2) fixed points keep their drawn level and are exempt from the cover bound (a fixed point under depth_min is flagged); (3) fixed_points are explicit 0-based positions (ref_10 gives [] and [0]); start / end / fonçage labels come from fixed_points_from_profile; (4) a level segment stays level (equality), so it stays flagged flat by the review; (5) variant B picks, among direction patterns adding at least one high / low point, the lowest excavation + equipment cost; net gain can be negative (mound: -2086 TND) and is shown, never hidden; removed drawn equipment is listed, no credit; (6) imposing the minimum slope on almost flat stretches can DEEPEN the line there: such new points above depth_max are flagged (PL1 P28-P31).
- DEMO headline PL1 (data/real/guattar, start + end fixed, no fonçage label in the meta): variant A saves 127.6 m3 excess excavation (1531 TND, DEMO price), max depth 2.53 -> 2.43 m, mean 1.43 -> 1.33 m, no new equipment; P22-P31 deepen to 1.5-2.43 m (slope 0.20 / 0.40 imposed on the flat stretch) so P28-P31 exceed 2.00 m: flagged; M10 flat length 772 -> 691 m, M10 equipment proposals 5 -> 7 (to be looked at). Variant B: -195.7 m3, +1 vidange (P27) and vidange P31 removed, net gain +548 TND (DEMO, discuss).
- Not done: Studio view / DXF layer PROJET_OPTIMISE / Excel (later steps); hydraulics re-run only when a pipe and scenario are passed (not done in the validation adapters).
- Note: one validate run concurrent with pytest showed 1 RED, two clean reruns PASS (outputs/validation files written by both).

## P6: project data + full run `profil` (2026-12-10)
- Status: GREEN | Tests: full `-n auto -m "not slow and not timing"` 1221 passed, 2 skipped (111 s); new tests/test_m14_intake.py (14) and tests/test_m14_cli.py (16: demo end to end, hand values P21 0.74 m, P34 1.62 m, H0 = 200.00 + 1.5, refoulement answers H0 = 240, Q = 20 m3/h = 5.5556 L/s, review stop, --accept-review, config save / --no-save, synthesis Excel, API endpoint, private PL1 skipped when absent). validate PASS 0 exact RED, ref_10 100 % green (units and refoulement_never_takes_gravity_default now real checks), ref_01-09 unchanged; demo OK.
- Files: src/hydra_etudes/m14_profil/intake.py, outputs.py, run.py (new); config/profile_intake.yaml (new, PROFILE_IMPORT_CONFIG_NAMES); config/network_scenarios.yaml (+ defaults.refoulement_head_above_highest_ground_m 25 DEMO); config/network_outputs.yaml (+ drawing.layers_m14); m10_reseau: scenarios.resolve (refoulement without H0 never takes TN + 30 m; override may carry `detail`), outputs.run_outputs (+ out_dir, extra), bundle (+ m14), workbook / note / drawing (hooks only when bundle.m14 is set); __main__ (command `profil`), api.py (POST /api/profil/intake), validation_registry (adapter m14_profil.intake).
- Decisions: (1) HMT -> H0 = suction level + HMT, suction = TN of the first point unless z_aspiration_m_ngt is given, said in the origin detail (à confirmer); (2) refoulement without H0 = highest TN of the profile + 25 m (DEMO), not a new formula of the engine, same Recorder step as the gravity rule; (3) M14 steps are kept out of the M10 trace (profondeur.json) so the M10 verdict and check counts do not change; (4) answers are saved by default only when an answers file is given; --no-save to skip; the file is edited in text (comments kept); (5) unit check: bare number read in L/s with a warning, velocity outside [0.2, 3.0] m/s names the other unit that would fit, never corrected silently; (6) unknown pipe type = gravity assumed and flagged, type asked first.
- Demo run (data/demo/DEMO_profil_synthetique.csv, 1.4 s calculation, ~7 s with imports): outputs/profil-demo-profil-synthetique/demo-profil-synthetique/ = profil_en_long.dxf, etude_adduction.xlsx, note_adduction.docx, profil_piezometrique.png, trace.json, results.json, profondeur.json, DEMO_profil_synthetique_NOM.inp. PL1 Guattar (refoulement, 73 points): 1.6-1.8 s, same files.
- Not done: Studio view of the review screen and the assistant dialogue (P7); interactive terminal questions (only answers file + API); an XLSX / PDF file holding several PL was not available to test the multi-PL folder layout end to end (synthesis tested on two runs).


## V9 P7 - Studio group « Profil en long » (spec_M14 §3, §7)
- Done: 8 views (Importer, Données du projet, Profil, Profondeur & pente, Pression & PN, Coup de bélier, Quantités & coût, Livrables) in the same structure as « Réseau depuis la carte » (server workspace + `profilView` / `resultView` wrappers + Assistant panel showing « provider · model », French labels in config/ui_fr.yaml `profil:`). Importer: drag and drop (PDF, DXF, DWG, CSV, XLSX), progress per sheet (OCR PDF), profiles found, table with green / blue / red cells, click = crop of the drawing (PDF by pypdfium2, DXF by ezdxf, cell framed) + correction field (origin `user`, history kept, French warning if TN - projet differs from the depth), small TN / projet plot, « Valider la lecture » enabled only without red cell, French install message when Tesseract / OCR libraries are missing. Données du projet: one question at a time (`intake.turn`), « je ne sais pas » = DEMO flagged « à confirmer », provider · model shown, answers read by rules never by a model. Profondeur & pente: depth classes by colour (and by name), flat stretches, optimised line before / after, m3 and TND saved, variant B apart, « proposition » badge, decision buttons only record the engineer's choice (files unchanged, `adopted` stays false). Livrables: Word, Excel, DXF (layer PROJET_OPTIMISE), EPANET, other files.
- Backend: src/hydra_etudes/m14_profil/studio.py (`ProfilWorkspace`, reading and run as background jobs polled by the page); api.py routes GET /api/profil, POST /api/profil/{upload,demo,correct,validate,answer,run,decision,assistant} (JSON only, 415 otherwise), GET /api/profil/{crop,results/<PL>,files/<PL>/<kind>}; run.py: `run_profil` split into read + `run_profiles` (same behaviour, CLI tests unchanged); upload kept in outputs/profil-entrees/; the demo CSV is read in place.
- Presentation: chapter « Profil en long » of 45 s (import 11, données 8, profondeur et ligne optimisée 14, livrables 12) after the 60 s chapter of M13; demo CSV read in place, every answer « inconnu », run in a TEMPORARY folder (`preview: true`), nothing written in outputs/, scenes skipped with the message if the user already holds an uncalculated import.
- Tests: tests/test_m14_studio.py 15 (routes, red cell / validation / correction history, PDF progress + crop, DXF crop, OCR missing message, dialogue, run + files + proposal never adopted + decision, preview run, assistant guard, model never given cells, views registered, every label read by the views exists in the config, chapter 45 s). Updated pinned counts of the earlier presentation tests because a chapter was added (tests/test_m11_studio.py 33 -> 37 scenes and +45 s; tests/test_m13_studio.py: the scene after the M13 chapter is now profil-importer); no assertion removed or loosened.
- Decisions: (1) the model never receives a value of a cell, only counts, answers and engine results (compact JSON, number guard); (2) unknown answers are listed as DEMO « à confirmer » even before the question is asked (they would be DEMO if skipped); (3) a user correction does not re-run the repair rules (the value is the user's), a French warning is shown when TN - projet and depth disagree; (4) a new answer or correction drops the former run results; (5) « je ne sais pas » added to config/profile_intake.yaml unknown_words.
- Verified in the built-in browser (server `python -m hydra_etudes studio --port 8766`, stopped afterwards): Importer with the demo CSV (250 green cells), a CSV with one red cell (button disabled, cell click, correction typed, history, button enabled), Données du projet (provider · model, answers via buttons, run), Profondeur & pente, Coup de bélier, no console error on the 8 views. NOT checked in the browser: the Présentation chapter (only by tests and by the same API sequence run from the page), drag and drop of a real file, OCR with real Tesseract (not installed here; fake engine in tests).

## P8: review (2026-12-10)
- Status: GREEN (OCR on the real PDF NOT RUN) | Tests: `pytest -n auto -q -m "not timing"` 1352 passed, 2 skipped (240 s); `pytest -q -m timing` 11 passed (51 s). Skipped: the 2 real-Tesseract tests (Tesseract absent). validate PASS 0 exact RED: ref_10 25/25 green, ref_10b 8 green + 12 grey (reading block) + 1 info; ref_01-09 unchanged. demo OK (119 checks, 0 fail). `profil` on data/demo/DEMO_profil_synthetique.csv (1.4 s) and on data/real/guattar/PL1_guattar_messiouta_refoulement.csv (1.6 s): OK.
- tests/test_references.py: PENDING_REFS = {"ref_10b_guattar_pl1"} (ref_10 removed). ref_10b stays because its 12 `reading` items need the OCR of the stroke PDF; the private no-grey test (ref_05 / ref_06 only) cannot be extended to ref_10b until the OCR can run. No test weakened, tests/reference and data/real untouched.
- Finding: `data/real/guattar/PROFIL ABD FINAL.pdf` (spaces; also in data/real/pl_pdf) exists, 1 page, no text layer; tests and registry look for PROFIL_ABD_FINAL.pdf (underscores), so they skip. Not renamed. Even found, it needs Tesseract.
- PL1 investigation: P22-P31 deepening and +2 equipment (ventouse P20, vidange P31) come from imposing the 0.40 % falling slope on the almost flat P20-P31 stretch (ground flat, so the line must go 1.2 m deeper); P20 / P31 then become a real hump / pit above the M10 prominence threshold (0.16 m; P20 was 0.14 m). Variant B (-195.7 m3, +1 vidange P27, -vidange P31, net +548 TND DEMO) is the better answer there. Explained in docs/RUN_REPORT_V9.md §5.
- Deleted the stray outputs/profil-entrees/rouge.csv (gitignored). Wrote docs/RUN_REPORT_V9.md, updated docs/PROGRESS.md (39 lines).
- Not committed (as requested).
