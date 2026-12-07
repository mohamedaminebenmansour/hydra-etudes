# RUN REPORT V7: « Nouveau réservoir » (M12), design from scratch at minimum cost

**PROTOTYPE – NOT FOR CONSTRUCTION.** Fresh run of 2026-12-07, after the final review (step N10).

> **Every input of the demo is DEMO**: `data/demo/nouveau_reservoir.yaml` is a **synthetic village** (no real client, place or survey). Prices (config/costs.yaml, TND), wind, seismic, soil, covers, crack class, life-cycle settings, type rules and optimiser ranges are **DEMO values, « à confirmer »**. Every cost and every verdict below is an **example** of what the engine does, not a conclusion for a real project.

## 1. What was built (N1-N9)
1. **Columns support** (N1, `m12_reservoir/columns_*.py`, config/columns.yaml): PyNite 3D frame (4 / 6 / 8 columns, vertical or 1:10, k bracing rings, ring beam + radial beams), FULL / EMPTY, wind and seismic at 0° and 180°/n, P-Delta, modal period fed to Housner, envelopes, buckling, panel drift, θ, soft storey; BAEL columns (N + biaxial M) and beams; footings + tie beams or ring raft, uplift of the windward column.
2. **Ground / semi-buried circular tank** (N2, `ground_*.py`, config/ground_tank.yaml): wall on raft, base fixity options, backfill K0, groundwater, flotation FS ≥ 1.1, soil pressure, settlement, 1 or 2 cells.
3. **Durability and pathologies** (N3, `durability.py`, config/durability.yaml): clear cover per face, roof slope, ventilation, overflow ≥ inlet, drain time, bracing stiffness, EN 1992-3 crack width (option, OFF); rules (exposure, cement, waterstops with lengths, puddle flanges, hatch, ladders) written in the note.
4. **Intake, need, levels, types** (N4): 34 questions as data (config/intake_reservoir.yaml), `reservoir_project.yaml` with every value sourced (user / owner / plan / demo), need by M1 + M11 24 h behaviour, radier level from the critical user (or an M11 study network), feasible types with French reasons.
5. **Cost** (N5, `cost.py`, costs.yaml `reservoir`): quantities × prices (concrete per class, steel per grade, flat / curved formwork, earthworks, waterproofing, waterstop, equipment per DN, ladder / hatch / railing, site 8 %) + 30-year life-cycle (inspection, cleaning, crack repair, renewals).
6. **Optimiser** (N6, `optimise.py`, config/optimiser.yaml): grid or Latin hypercube + one refinement, every variant = full design loop + durability + cost (no shortcut), cache, 10 processes, ranking, Pareto (cost vs smallest margin), rejections counted, cheapest per type, top 3, sensitivity.
7. **Free AI assistant** (N7, `assistant.py`, `llm_guard.py`): intake dialogue, confirmation table, paragraphs, review sheet, chat with « et si » = proposed change + Relancer, NUMBER GUARD, provider and model shown on every answer.
8. **Justification file** (N8): `note_reservoir.docx`, `annexes_reservoir.xlsx` (formulas q × p next to the engine values), `plan_variante.dxf`, `fiche_revue.docx`.
9. **Studio group « Nouveau réservoir »** (N9): 10 views + Assistant panel on each, 3D of the chosen variant (click an element → its checks), Présentation +5 scenes / 60 s.

## 2. ref_08 (tests/reference/ref_08_nouveau_reservoir.yaml)
Validator: **ref_08 100 % (12 green, 1 grey = the info note of columns_portal), PENDING_REFS empty**; ref_01 to ref_07 unchanged.

| Block | Item | Expected | Engine | Result |
|---|---|---|---|---|
| ground_tank_hoop | T base | 200.0 kN/m | 200.0 | green |
| | As | 12.12 cm²/m | 12.12 | green |
| uplift_semi_buried | uplift | 1764.9 kN | 1764.9 | green |
| | rule FS ≥ 1.1 | G 1500 FAIL, G 2000 PASS | FS 0.850 FAIL, 1.133 PASS | green |
| columns_portal | shear per column | 25.0 kN | 25.02 (+0.07 %) | green (< 2 %) |
| | base moment | 50.0 kN m | 50.16 (+0.32 %) | green |
| | note | PyNite vs hand portal | – | info |
| optimiser_properties | deterministic | true | same seed → same ranking (run twice) | green |
| | top 3 pass every check | true | true | green |
| | best ≤ demo design | true | true | green |
| | rejected reasons counted | true | true | green |
| llm_number_guard | invented number rejected | true | mocked paragraph replaced by the rules template | green |
| | provider shown | true | `answered_by` on every answer | green |

## 3. Demo optimiser result (100 m³ village, radier 20 m above ground)
Need and levels (all DEMO): 900 inhabitants → 1477 at 25 years, peak day 276.5 m³/d (incl. 20 % losses), supply 20 h from 23 h (outside the STEG peak): regulation 69.1 + fire 30 = 99.1 → **100 m³**, 1 cell; radier = 105 + 10 (1 bar) + 5 (losses) = **120.0 m**, ground 100 m → **20.0 m**: elevated. Ground and semi-buried are not feasible (20 / 22 m too low). Types varied: shaft and columns.

**256 variants** (shaft 215, columns 41), **154 compliant, 102 rejected**. First failing check of the rejected: clear cover on the water face 74, foundation face 17, other faces 9, bracing stiffness 2. Compliant = design loop converged and every engine (M2-M6, bars) and durability check passes.

| | Demo design (shaft 20 m) | Best variant (rank 1) | Cheapest shaft (rank 31) |
|---|---|---|---|
| Type | tower on shaft, Hw/D 0.6, shaft 0.25 m, raft 0.80 m | **6 vertical columns Ø 0.40 m, 3 bracing rings, ring raft 1.50 × 0.60 m**, Hw/D 0.7 (D 5.70 m, Hw 3.95 m), wall 0.20 m, bottom slab 0.25 m, C25 / FeE400 | Hw/D 0.6, Dshaft/D 0.7, shaft 0.20 m, raft 0.80 m |
| First cost | 160 628 TND | **117 537 TND** (1 166 TND/m³) | 156 145 TND |
| Life-cycle 30 years | 220 600 TND | **171 243 TND** | 211 010 TND |
| Checks | **rejected**: M12.DUR.COVER.check_water | all pass | all pass |
| Concrete / steel | – | 75.1 m³ / 5 757 kg (76.7 kg/m³) | – |

- **Saving: −22.4 % on the life-cycle cost** (−26.8 % on the first cost), same DEMO prices.
- **Why the demo design is rejected**: the tank engine (demo, 119 checks, 0 fail) does not check covers per bar size. The M12 durability check does: the bottom slab top face (water side) needs HA25; with the concrete cover of the config, the **clear cover to the HA25 bar is 2.75 cm < 3 cm** required on the water face. The demo itself is unchanged (1147 steps, 119 checks, 0 fail, raft 8.45 m); the finding is shown, not hidden. A thinner bar (HA20) or a larger cover would make it compliant; the engineer decides (open point E-N3).
- Smallest margin of the winner: **M5.COL.check_MRd ≈ 0.002 %** (the columns are sized by the loop to their exact resistance, as the shaft M_Rd): this is a design-to-limit, not a weakness of one variant; the Pareto front is therefore mostly a cost ranking.

**Top 3** (all columns, ring raft, C25 / FeE400): 1) 6 columns, Hw/D 0.7: 117 537 / 171 243 TND; 2) 6 columns, Hw/D 0.6, bottom slab 0.30 m: 117 855 / 171 725; 3) 6 columns, Hw/D 0.6, bottom slab 0.25 m: 119 158 / 173 066 TND. **Pareto: 10 variants** (6 on columns, 6 or 8 columns, then 4 shafts with margins 3-6 %). Cheapest shaft: rank 31 (life-cycle 211 010 TND).

**Sensitivity** (finished dimensions re-checked; if a check fails, the loop is rerun and the extra cost given):

| Case | F1 | F2 | F3 |
|---|---|---|---|
| soil q_adm −25 % | **fails** (raft 1.50 → 2.25 m), +3.0 % | **fails** (raft 1.50 → 2.00 m), +2.0 % | **fails** (raft), +2.0 % |
| ag +0.05 g | **fails** (raft 1.50 → 1.75 m), +3.8 % | passes | passes |
| wind +20 % | passes | passes | passes |
| prices ±20 % | ±20 % | ±20 % | ±20 % |

The winner is cheap **because** it is sized to the DEMO soil (200 kPa, no geotechnical study): a real soil report is the first thing to obtain.

## 4. Speed
Cold run of 2026-12-07 (cache rebuilt because the engine source changed), 10 processes, 6 physical cores:

| Type | Variants computed | Speed |
|---|---|---|
| shaft | 215 | **4.28 variants/s** |
| columns | 41 | **0.27 variants/s** |
| all | 256 in 203 s | 1.26 variants/s |

- CLI total **258.7 s** cold (sensitivity, demo costing and the 4 files included), **56.8 s** from the cache (« Vitesse : non mesurée, aucune variante calculée (256 en cache) »). Demo tank 5.1 s, Chaâmba 2.2 s.
- **Target 10 variants/s for the shaft: NOT reached** (4.3 /s). Each shaft variant runs the full design loop: 1.4-2 s per variant per process (M5 shaft M_Rd bisection ~0.6 s, PyNite ~0.4 s, trace formatting), on 6 physical cores. A columns variant runs the PyNite 3D frame (P-Delta + modal) at every loop iteration: ~15× slower. No check was skipped to go faster (spec: « no shortcut »). Ways to reach it, not done: vectorised M_Rd, skip trace formatting for the non-retained variants, fewer loop iterations from a better start.
- Full `pytest` after an engine edit: 1057 passed in 48 min (the optimiser tests rebuild their cache); about 4-5 min when the cache is valid.

## 5. Free AI assistant (local, no paid API)
- **Provider**: `ollama` at http://localhost:11434 (config/ai.yaml), model chosen from the installed list by the preference order gemma4:12b, qwen3.5:4b, llama3, mistral (coder models excluded, no `:cloud` model unless allowed): **llama3** on this PC. Anthropic and Gemini remain options; no Gemini key on this PC (no real Gemini test).
- **Real test (CPU only, RUN_LOG « N7 real Ollama test »)**: llama3 S1 49.6 s (cold start 62.7 s), S2 8.3 s, S3 16.6 s (missed « nappe 3 m »), paragraph 22.8 s, JSON valid 4/4. **mistral** tried: more exact (3/3) but 63-73 s per extraction (above 60 s): llama3 kept. The guard rejected no number of either model's paragraph.
- **Fallback rules**: model down, timeout, bad JSON, no key → `rules` (offline, word-based) + visible notice. A model value is kept only if the answer holds it (number written, choice or text found) and it passes the question's range.
- **NUMBER GUARD**: every number of a model text must be a value of the compact results JSON (unit from the key suffix, written rounding or 0.5 %); any other number → the paragraph is replaced by the rules template with the reason. The AI never produces a result number; tests never reach a real model (conftest).
- **Model shown**: « Répondu par ollama · llama3 » or « règles intégrées » on every answer in the Studio, the CLI summary and the Word note label « Texte rédigé par l'assistant IA – à relire — provider · model ».
- N10 review made the guard and the intake stricter (see § 8).

## 6. What the engineer must confirm (open points N1-N9)
1. **Covers vs bar size** (N3): HA25 at 4 cm to the axis gives 2.75 cm clear < 3 cm: raise the cover, cap bars at HA20, or let durability drive the loop? It decides 100 of the 102 rejections and the rejection of the demo design.
2. **Columns frame** (N1): rigid deck (ring / radial beams × 100), fixed bases, buckling k 0.7, tie force max(N/12, 20 kN), uplift FS 1.0, no wind shielding, bottom slab ignoring the radial beams.
3. **Ground tanks** (N2): K0 0.5, pinned-base factors 0.5 / 0.6, γsat 20, seismic of a rigid tank (EC8-4 A.3.2 to do), earth relief when full, soil modulus 20 MPa, partition HA25 (600 m³: counterforts or thicker).
4. **Durability** (N3): crack control class and fct (EN 1992-3 option OFF; ON fails band 1 on every type), XC4 asks C30/37 while the engine uses fc28 25 MPa, drain Cd 0.6, vents 2 × 0.20 m, overflow head.
5. **Need and types** (N4): volume classes, footprint factors, tower limits 40 / 25 m and minimum 3 m, groundwater margin 0.5 m (high groundwater refuses semi-buried although N2 designs against uplift), real supply regime (24 h supply fails the STEG peak check).
6. **Cost** (N5): real BPU (all prices DEMO), **no height surcharge for elevated concrete / formwork** (elevated types are under-priced), excavation without slopes or rock, life-cycle 30 years at r = 0, crack bands; steel ratios out of range (bottom slab 274 kg/m³, columns 67.5, bracing 75).
7. **Optimiser** (N6): margin definition of the Pareto (sized-to-limit checks ≈ 0 %), robustness of the winner to soil −25 % and ag +0.05 g, the explored ranges.
8. **Outputs** (N8, N9): DXF checked by ezdxf only (not AutoCAD), no rebar drawn on columns / ground drawings, « 1 page » review sheet checked by size only, « Relancer » never run for real from the Studio, 3D for the chosen variant only.

## 7. How to run (PowerShell, in the project folder)
```
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml
.venv\Scripts\python.exe -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml --ia
.venv\Scripts\python.exe -m hydra_etudes studio
.venv\Scripts\python.exe -m hydra_etudes validate
```
- `nouveau-reservoir` writes `outputs\nouveau-reservoir-<name>\` (results.json, trace.json, ranking.csv, note_reservoir.docx, annexes_reservoir.xlsx, plan_variante.dxf, fiche_revue.docx). Paragraphs = rules by default; `--ia` = the configured provider (Ollama llama3) through the NUMBER GUARD. A cold run takes about 4 min (cache in `outputs\nouveau-reservoir-cache\`, invalidated by any change of config or engine source); from the cache about 1 min.
- Studio → **Nouveau réservoir**: Questions (answer the assistant or keep the demo, confirm the table), Besoin & niveaux, Types possibles, Variantes (green = all checks pass, cheapest on the left), Comparaison, Variante retenue (3D, click an element), Sensibilité, Risques & durabilité, Revue ingénieur, Livrables. A model is asked only on a click; « Relancer » runs the CLI in a separate process (about 4-5 min).
- Ollama: install from ollama.com, `ollama pull llama3`, keep it running. Without it everything works with the rules.

## 8. Final review (N10): defects corrected (each with a failing-first test)
1. **CLI speed from the cache**: a run read entirely from the cache printed « 0.00 variantes/s ». It now prints « Vitesse : non mesurée, aucune variante calculée (256 en cache) », and the cache hits on every run. Test `test_cli_speed_when_every_variant_comes_from_the_cache`.
2. **NUMBER GUARD, unit**: a number written with a unit was accepted when it equalled a unitless value (« 256 m » passed because there are 256 variants, « 74 TND » because 74 variants were rejected by cover). A number with a unit now matches only values of that unit. Found with it: « m3 / m2 » were masked as plain text, so « 154 m3 » counted as a number without unit; they are now read as units. The review paragraph key `marge_min` became `marge_min_pct` (it is a percentage). Test `test_guard_a_number_with_a_unit_needs_a_value_of_that_unit` (3 cases); the rules templates still pass the guard.
3. **Intake, one number in two questions**: llama3 read « sol à 2 bars » as the soil AND the minimum pressure (both in range, so accepted). Now a number written once can feed one question only: the question the rules read with the same value keeps it, the others are set aside with a French warning « Le nombre … est écrit une seule fois mais le modèle le donne à plusieurs questions … à préciser »; when the number is written twice, both are kept. Test `test_one_written_number_is_not_given_to_two_questions`.

No engine formula, DEMO value or result changed (demo 1147 steps, 119 checks, 0 fail, raft 8.45 m; ref_01-08; Chaâmba; best variant 117 537 / 171 243 TND).

**Independent recomputation** (separate numpy script, no engine import; reads the delivered files only to compare): Pn 1477, Qmax_j_tot 276.494 m³/d, V_reg 69.124 m³, V_total 99.124 → 100 m³, radier 120.0 m, Hs 20.0 m; chosen variant: concrete 75.065 m³, water 1007.9 kN, G full 2904.9 kN, **one column under FULL** N = (G − raft + Q) / 6 = 421.49 kN (ELS) / 570.40 kN (ELU), **ring raft** σ = 127.52 kPa (ELS FULL) / 172.43 kPa (ELU FULL) ≤ 200 kPa; **first cost** Σ q × p of the 22 lines of annexes_reservoir.xlsx = 108 830.41 + 8 % = **117 536.85 TND**, life-cycle **171 243.36 TND**, saving 22.374 %: all equal to the engine (largest difference 0.0001 %).

**Run of everything (2026-12-07)**: pytest **1057 passed**; `validate` PASS, 0 exact RED (ref_01-06 100 %, ref_07 225 OK / 3 grey owner / 1 info, ref_08 12 OK + 1 info); `demo` 1147 steps, 119 checks, 0 fail, raft 8.45 m; `nouveau-reservoir` exit 0, same results; `etude-aep` Chaâmba exit 0 (13 of 127 checks not satisfied, as before, 2.2 s). Studio API on an own server (port 8781, stopped after): GET /api/reservoir 200 (1 study), /api/reservoir/nouveau-reservoir-nouveau-reservoir/study 200 (805 Ko, 0.57 s, 0.04 s cached), unknown study 404, /api/assistant/status 200 « ollama · llama3 » (model list read, no model asked).

Also reviewed, nothing to fix: privacy (`data/real/*` ignored except chaamba, no PDF, no key in git status).

**Still open from the review** (not clearly defects, left as they are): a number written *without* unit may still match any value of the JSON (a count of 6 could cover « 6 »); the rules intake is word-based (unusual wording missed); PyNite modal « invalid value in sqrt » warnings on some columns variants (mode not used); the review sheet « 1 page » is checked by size only.

## 9. Your friend's reservoirs (data/real/reservoirs/)
**How to add one**:
1. Copy `data\templates\reservoir_existant\` to `data\real\reservoirs\<name>\` (one folder per reservoir).
2. Fill `reservoir.yaml` with what is known (type, capacity, levels, tank / shaft / columns / foundation sizes, materials and covers, soil q_adm, groundwater, ag, wind, equipment DN, real quantities and the real contract amount with its year and source). Leave unknown values `null`.
3. Put the plans, note de calcul and BOQ (PDF) next to it and list them in `documents`.
The folder is **private**: `data/real/*` is gitignored (only `data/real/chaamba/` is public); nothing there goes to GitHub.

**What the engine does with them today: nothing yet.** Honest state after N10: the template exists and is committed, but **no loader, no adapter and no test reads `data/real/reservoirs/`** (spec_M12 §3 says « later »). No real reservoir has been given yet.

**Planned (next step)**, for each filled reservoir, as a private test (skipped when the folder is absent, like ref_05 / ref_06):
1. Loader `reservoir.yaml` → a `reservoir_project.yaml` (need, levels, site, environment with origin `plan`) + the built design as one variant (type, D, Hw, thicknesses, columns or shaft, foundation, concrete / steel).
2. **Check of the real design**: run it through the same loop + durability + cost. Expected: it is **found among the compliant variants**, or **the failing check is named and explained** (e.g. a cover, a DEMO soil value, a price), never silently ignored.
3. **Cost**: engine quantities vs `quantities_real` (concrete, steel, formwork) and engine first cost vs `cost_real` (this is how the DEMO prices get calibrated into a real BPU).
4. **Optimised alternative**: the optimiser on the same inputs, with the cheapest compliant variant and the saving against the real design, labelled DEMO until the prices are real.
Only then can « minimum cost » be compared with what was actually built.

## 10. Questions for the owner
1. Give one or more real reservoirs (§ 9), with the BOQ and the contract amount: it calibrates prices and tests the engine on a real design.
2. A real BPU (unit prices) for `config/costs.yaml`, with a height surcharge for elevated work.
3. A soil report for any real site (the winner is sensitive to soil −25 %).
4. Engineer: the cover rule (§ 6.1), the crack class, the columns frame assumptions.
