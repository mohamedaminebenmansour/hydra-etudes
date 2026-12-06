# RUN REPORT: « Étude AEP de A à Z » (M11), validated on the real Chaâmba study

**PROTOTYPE – NOT FOR CONSTRUCTION.** Fresh run of 2026-12-06, after the final review (step E8).

> **Source of the data**: public study JICA / DGGREE, *AEP Chaâmba* (gouvernorat du Kef, délégation Dahmani, secteur Zouarine), avant-projet détaillé 2001. Main report https://openjicareport.jica.go.jp/pdf/11645686_01.PDF, annexes (calcul hydraulique, comportement du réservoir, coup de bélier) https://openjicareport.jica.go.jp/pdf/11645686_02.PDF. The values were typed into `data/real/chaamba/` (committed, public).
> **DEMO values** (config/etude_aep.yaml, each marked « DEMO – à confirmer »): livestock dotation and cap, loss rate, peak-day coefficient, HMT margin and singular losses, pump efficiency, riser losses, pump stop time, cover, prices. Everything that depends on them is an **example**.

## 1. What was built
1. **Project file** (`data/real/<name>/project.yaml` + CSV files): source, population, dotations, reservoir, pumping, rising main, network. Values that the report gives twice and that disagree are kept as they are and listed as **INCONSISTENT** notes (never corrected).
2. **Calculation** (`src/hydra_etudes/m11_etude_aep/`, each value a CalcStep, 1639 steps, 127 checks):
   demand (population, domestic + livestock + losses, peak day, monthly pumping) ; reservoir behaviour over 24 h (the study's schedule and a proposed one that avoids the STEG peak) ; pumping (static lifts, Colebrook and Hazen-Williams losses, HMT, power, hours) for **both** rising-main variants ; network (own tree solver, Hazen-Williams exponent 1.85 and 1.852, dynamic and static cases, J max « HI », PN per pipe, EPANET cross-check with WNTR) ; water hammer of the rising main (calculated celerity, Joukowsky / Michaud, allowed surge, protection flag) ; quantities (lengths per DE / PN, trench, appurtenances, DEMO cost).
3. **Comparison with the study** (`compare.py`): 283 values side by side, each with a status.
4. **Files** (`outputs/etude-chaamba/`, French): `note_apd.docx` (10 chapters + 9 annex tables, source cited), `annexes_etude.xlsx` (7 sheets in the study's layout), `synoptique_reseau.dxf`, `comportement_reservoir.png`, `reseau_dynamique.inp` / `reseau_statique.inp`, `trace.json`, `results.json`.
5. **Hydra Studio**, group « Étude Chaâmba »: 8 views (Besoins, Réservoir, Pompage, Réseau – Schéma, Réseau – Carte, Coup de bélier, Quantités, Comparaison) + a 60 s chapter in Présentation.

## 2. ref_07 (tests/reference/ref_07_chaamba.yaml), item by item
Validator: **225 green, 0 red, 3 grey (owner), 1 info**. ref_01 to ref_06 unchanged (100 %).

| Block | Item | Result | Comment |
|---|---|---|---|
| network_dynamic | flows (12 pipes) | green, exact | tree: flow = sum of the demands downstream |
| | velocities (12) | green | ≤ 0.005 m/s (study rounded to 0.01) |
| | head loss J (12) | green | ≤ 0.42 % with exponent **1.85** (see § 3) |
| | HGL and pressure (13 + 13) | green | ≤ 0.10 m (node 29) ; tolerance 0.15 m |
| | min_pressure_node | info | node 11 (reservoir, 0.75 m) ; first junction 19 at 2.13 m |
| network_static | pressure (13) | green | ≤ 0.004 m |
| | **pn_choice** | **grey (owner)** | see § 5, question 1 |
| reservoir_behaviour | 96 hourly volumes, never empty, min été 2017 = 2.78 m³ | green | ≤ 0.004 m³ |
| monthly_pumping | 24 daily volumes + 24 pump hours | green | from the study's annual volume (see the note below) |
| pumping_hmt | static lift of the surface pump 100.14 m | green, exact | 776.54 − 676.40 |
| | HMT 132 m | green, approx (25 %) | DE75 Colebrook 117.0 m: −11.4 % (see § 3) |
| water_hammer | surge without protection 13.77 m | green, approx (± 0.35 m) | DE75, a = 340 m/s calculated: 11.70 m ; with a = 400 m/s: **13.77 m** |
| | **protection_effect** | **grey (owner)** | no expected value in ref_07 |
| quantities | total length 8512.93 m | green, exact | |
| | **by_DE_PN_m** | **grey (owner)** | DE90 differs only by pipe 9 (PN rule) |

What a green means here: the network, the monthly table and the reservoir are **the study's arithmetic redone** from the study's own inputs (lengths, diameters, demands, reservoir heads 774.79 / 776.49 m, day volumes, annual volume). They prove that our formulas and conventions are the study's. They do not prove the study's needs (§ 3, demand).

**Independent check** (separate script, own formulas, no engine import): dynamic pressures with n = 1.85 at nodes 18 / 24 / 311 = 12.09 / 78.75 / 19.69 m (engine identical; study 12.12 / 78.80 / 19.79) ; hiver 2002 volumes at 6 h / 7 h / 23 h = 17.924 / 13.772 / 6.440 m³ (engine identical; study 17.92 / 13.77 / 6.44) ; DE75 PN16 (Di 61.4 mm, V 0.338 m/s) a = 339.8 m/s, ΔH = 11.70 m, with 400 m/s 13.77 m (engine identical) ; lengths per DE 110 / 90 / 75 / 63 = 2566.84 / 919.64 / 1468.93 / 3557.52 m, total 8512.93 m (engine identical).

## 3. Comparison with the study: 283 values
**260 OK, 4 APPROX, 6 INCONSISTENT, 9 NON REPRODUIT, 4 À DÉCIDER** (sheet « Comparaison » of the Excel file, view « Comparaison »).

- **Hazen-Williams 1.85 vs 1.852.** EPANET and the textbooks use 1.852 with the SI constant 10.67. The study's software used **1.85 with the same 10.67**. Changing only the exponent multiplies J by (C / Q)^0.002, about **+2 %** for these flows. With 1.85 we find the study within 0.42 % (J) and 0.10 m (pressures); with 1.852 the gap reaches 0.8 m at the end of the network (node 311: 20.58 m against 19.79 m). The engine uses 1.85 for Chaâmba (`projects.chaamba.hw_exponent: legacy`), 1.852 for a new project, and always reports both. WNTR (1.852) agrees with our solver run at 1.852 within 0.1 m.
- **Demand: NON REPRODUIT (8 rows).** With the report's population and dotations only, the domestic need is 15.6 m³/d (2002). The study's mean day is 27.7 m³/d: 12 m³/d come from livestock (3698 heads) and losses, but the report gives **neither the livestock dotation nor the loss rate**. Our DEMO values (5 L/head/d capped at 25 % of the domestic need, 15 % losses, Kj 1.25) give 22.5 m³/d (−19 %) in 2002 and 30.2 m³/d (−11 %) in 2017. Not tuned. The 8 rows: mean day, peak day, annual volume, pump hours, for 2002 and 2017.
- **Pump hours 2002: APPROX + INCONSISTENT.** 27.7 m³/d / 3.6 m³/h = 7.69 h, the report says 8.0 h.
- **HMT 132 m: APPROX (2 rows).** Surface pump, DE75 rising main: 117.0 m (Colebrook) / 119.5 m (Hazen-Williams) ; DE110: 111.2 / 111.5 m (all with 10 % DEMO margin). The implicit margin of the study would be 24 % (DE75) or 31 % (DE110): not plausible. The **submersible pump** gives 129.7 m ((115.95 + 2) × 1.10), 1.7 % from 132 m: **132 m is probably the submersible pump's HMT**, to confirm. The validator item is green only because ref_07 allows 25 %.
- **Surge 13.77 m: APPROX (DE75), NON REPRODUIT (DE110).** Our calculated celerity of PE100 (E = 1.1 GPa DEMO) is 340 m/s → 11.70 m. With the usual 400 m/s and DE75 PN16 it is **exactly 13.77 m**: the study most likely used a = 400 m/s and DE75. DE110 gives 3.73 m only: the study's water hammer was calculated with DE75. Our criterion requires protection for DE75 (down-surge at the high point −11.0 m < −7.0 m) and not for DE110, which agrees with the study's air vessel (band 2.97 m at start-up).
- **STEG peak (19 h – 23 h).** The study's schedule pumps at 19 h in **3 of 4 cases** (été 2002, hiver 2017, été 2017); if hour h of the annex means [h−1, h), it is hiver 2002 at 23 h instead. Neither reading respects the rule in all 4 cases. The study's schedule is reproduced as it is (3 failed checks, shown). The proposed schedule never pumps in the peak, runs the same hours in 3 cases (8 h instead of 6 h in hiver 2002), and keeps more water (minimum 9.6 m³ instead of 2.78 m³ in été 2017).
- **INCONSISTENT (6)**: reservoir 50 / 20 m³ (20 used, as annex 4) ; rising main 3124 / 2783 m ; rising main DE75 or DE110 (both calculated) ; network length 8512.93 / 8514 / 8415 m ; PN rule vs pipe 9 ; pump hours 2002.
- **À DÉCIDER (4)**: pipe 9 PN (1), DE90 PN10 and DE90 PN16 lengths (2), protection effect (1). See § 5.

Checks not satisfied in the run (13 of 127, they are results): J > 10 m/km on pipes 1, 3, 9, 11 (exactly the study's « HI » pipes) ; static pressure > 100 m at nodes 2 (100.99 m) and 24 (101.71 m) ; STEG peak × 3 ; DE75 water hammer (cavitation, protection) ; submersible absorbed power 2.31 kW > 2.2 kW installed (DEMO efficiency 0.55) ; pump hours 2002 in the data.

## 4. Final review (E8): defects corrected
1. **Validator note named a rejected option as « closest to reference ».** The M11 adapters gave only the other options as alternatives, not the adopted value. For every ref_07 head loss the report said « closest: exposant 1.852 », although 1.85 is 5 to 10 times closer (pipe 1: +0.26 % against −1.73 %). The adopted value is now in the list, labelled « (retenu) », as in the other references. Now: 1.85 closest on 39 items, EPANET on 9 and 1.852 on 3 (node 19 and static case, differences ≤ 0.01 m), 400 m/s for the surge, submersible pump for the HMT. Test `test_ref_07_alternatives_include_the_adopted_value`. No result changes.
2. **A check that could never fail.** The DE110 variant takes its length from project.yaml, so its « length of the variant = length of project.yaml » check compared 3124 m with itself. It is now an info step (DE75 keeps its real check; two sections without a length are refused). 1640 → 1639 steps, 128 → 127 checks, same 13 failures. Test `test_variant_length_check_only_when_it_can_fail`.

Also reviewed, nothing to fix: no study result (expected columns, HMT 132 m, envelopes) is used in a calculation (they are read in `compare.py` and comparison steps only) ; every coefficient comes from the configs ; the OpenTopography key is read from the environment only, removed from error texts, never written (cache files are named by dataset and box) ; Leaflet, tiles and the DEM request start only after a click (Studio routes checked: GET network, study, elevation_check = 200 ; POST nodes_xy without JSON = 415 ; unknown project = 404 ; without the key the elevation check says « désactivée »). The output files open: Word 10 chapters + annexes, French, PROTOTYPE banner ; Excel 7 sheets ; DXF audit 0 error ; both .inp files run in WNTR (static: node 2 = 100.99 m, node 24 = 101.71 m, as the study).

## 5. Waiting for the owner: the 3 grey items
1. **pn_choice** and **by_DE_PN_m** (one decision). The study's written rule « PN16 if static pressure > 100 m » gives PN16 to pipe 10 (node 24: 101.71 m) **and to pipe 9** (node 2: 100.99 m). The study's quantity table keeps pipe 9 in PN10 (DE90 PN10 = 920 m = pipes 4 + 5 + 9). The engine applies the written rule.
   - Option A: pipe 9 is PN16 (the rule is right, the study's table is not). ref_07 `pn_choice` and `by_DE_PN_m` must then be edited by the owner (DE90_PN10 500.62 m, DE90_PN16 419.02 m).
   - Option B: pipe 9 stays PN10 as in the study. Then the rule must change, e.g. « > 101 m », or the pressure must be taken somewhere else than at the downstream node. Give the rule and it goes in config `pn_rule`. With pipe 9 in PN10 all lengths already equal the study (info line « PN de l'étude » in the note).
2. **protection_effect**: status `exact` in ref_07 but no expected value, so nothing can be compared.
   - Option A: give the expected flag (e.g. `{DE75: protection required, DE110: none}` or only « protection required »). It is then compared with the engine's flag.
   - Option B: change the status to `info` (the engine's flag and the study's air vessel envelope are shown side by side, not judged).

## 6. How to run (PowerShell, in the project folder)
```
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m hydra_etudes etude-aep data/real/chaamba/project.yaml
.venv\Scripts\python.exe -m hydra_etudes validate
.venv\Scripts\python.exe -m hydra_etudes studio
```
- `etude-aep` takes about 2 s and writes `outputs/etude-chaamba/`. Exit 0 also when checks fail: failed checks are results.
- Studio, group « Étude Chaâmba »: the 8 views read the same study (computed on the first request, kept until a file of `data/real/chaamba/` changes).
- **Placing the nodes**: view « Réseau – Carte » → « Afficher la carte » (the only moment the browser goes to the internet: Leaflet, OpenStreetMap or Esri tiles) → « Placer les nœuds »: click each node in order, drag to correct, the drawn length of each pipe is compared with the study's (orange above 30 %) → « Enregistrer » writes `data/real/chaamba/nodes_xy.csv`. Without the file, the map shows an approximate circle around Dahmani.
- **Elevation check** (optional): set `$env:OPENTOPOGRAPHY_API_KEY = "<your key>"` (free account on opentopography.org) before starting the Studio, place the nodes, then « Vérifier les altitudes »: the server reads Copernicus GLO-30 once (cache `data/cache/`) and compares each node with the study's level (orange above 10 m). The key is never written to a file or shown. Not run yet against the real API.

## 7. Still missing
- **Coordinates of the 13 nodes**: not in the report. Without them: no real map, no elevation check, no plan in the DXF (schematic synoptic only).
- **Rising main**: DE75 (600 m PN16 + 2524 m PN10) or DE110 PN10, and 3124 m or 2783 m. Both variants are calculated everywhere (HMT, water hammer, quantities), none is chosen. No long profile: the high point is taken at the arrival into the reservoir and the low point at the wellhead.
- **Position of the Zouarine sector**: the map circle is centred on Dahmani (35.94 N, 8.83 E, « approximatif, à confirmer »).
- **Livestock dotation, loss rate, peak-day coefficient** of the study: needed to reproduce the needs.
- **Transient simulation** (e.g. TSNet) and **air vessel sizing**: not done. The protection flag is a criterion, not a calculation of the vessel. The down-surge check uses the pump surge at the arrival into the reservoir, which is severe.
- Pump curves, real efficiencies and prices: DEMO.

## 8. Questions for the owner
1. **Pipe 9 (3 → 2, DE90, 419 m): PN10 or PN16?** Option A or B of § 5.1. Then edit ref_07 `pn_choice` / `by_DE_PN_m` (A) or give the rule (B).
2. **protection_effect** in ref_07: expected flag (A) or status `info` (B)?
3. **Rising main**: which diameter and which length were built (DE75 or DE110; 3124 m or 2783 m)? Is there a long profile?
4. **HMT 132 m**: is it the submersible pump's HMT? What is the surface pump's HMT?
5. **Celerity**: should the engine keep the calculated 340 m/s (PE100, E to confirm) or adopt 400 m/s as the study did?
6. **Livestock and losses**: dotation per head, loss rate and peak-day coefficient used by the study, if known.
7. **STEG peak**: in annex 4, does hour h mean [h, h+1) or [h−1, h)? Was pumping at 19 h accepted?
8. **Coordinates**: can you place the 13 nodes (view « Placer les nœuds »), or give the plan with coordinates? Where is the Zouarine sector?
9. **DEM check**: run it once with your OpenTopography key after placing the nodes.
10. Engineer, to confirm: k = 1.25, cavitation margin 2 m, PE100 modulus, 10 % HMT margin, efficiency 0.55, riser losses 2 m, pump stop time, cover 0.80 m, minimum dynamic pressure 10 m.
