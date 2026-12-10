# RUN REPORT V9: « Importer un profil en long » (M14), any drawing → checked profile → every study → depth review and optimised line

**PROTOTYPE – NOT FOR CONSTRUCTION.** Fresh run of 2026-12-10, after the final review (step P8).

> **Read this first.** The OCR reader of the stroke PDF (`PROFIL ABD FINAL.pdf`) was **NOT RUN on a real drawing**: Tesseract is not installed on this machine, so the real-PDF reading (ref_10b `reading` block) is untested and its 12 items stay grey. Everything else below was run for real. The PL1 numbers come from the **hand-read CSV** `data/real/guattar/PL1_guattar_messiouta_refoulement.csv` (private, not modified), not from the OCR.

## 1. What was built (P1-P7)
Package `src/hydra_etudes/m14_profil/` (M10 reused, no new hydraulic formula; config in `config/profile_import.yaml`, `profile_rules.yaml`, `profile_intake.yaml`):
1. **Model + simple readers** (P1): `ReadProfile` (points, per-value status confirmed / repaired / review, source box), CSV / XLSX reader, wrapper of the M10 text-PDF import, title parsing (type, DE, PN), repair by the table's redundancy (projet = TN − écart, abscisse = previous + partial distance, tolerance 0.015 m), join of sheets (joint point kept once, mismatch = failure), writer of CSV + meta.json (same format as `import-pl`).
2. **DXF profile drawing + DWG** (P2): rows found by their French labels, column = nearest tick, equipment words → nearest column; DWG only through an external converter (ODA / dwg2dxf) if its path exists, else a French export message.
3. **OCR reader of stroke PDFs** (P3): grid detection, 1200 dpi cell crops, rotation −90°, whitelist `0123456789.-P`, repair as P1; the engine is a swappable function (Tesseract is only the default); missing library = French install message, nothing crashes.
4. **Depth and slope review** (P4, `depth.py`): depth per point, classes, excess area and volume above the target, flat stretches, high / low points, cost, every value a CalcStep.
5. **Optimised line** (P5, `redesign.py`): linear programme (scipy linprog) keeping the pipe cover and the minimum slopes; variant B (reverse some segments, add vidange / ventouse) shown apart; the M10 hydraulics are re-run before and after; the result is always a proposal, never adopted.
6. **Project data + full run** (P6, `intake.py`, `run.py`, CLI `profil`): asks only what the drawing cannot give; unknown = DEMO « à confirmer »; a refoulement never takes the gravity default; runs M10 per PL and writes every file (DXF with layer PROJET_OPTIMISE, Excel sheet « Profondeur et pente », Word chapter, profondeur.json, synthesis Excel when several PL).
7. **Studio group « Profil en long »** (P7): 8 views (Importer, Données du projet, Profil, Profondeur & pente, Pression & PN, Coup de bélier, Quantités & coût, Livrables), coloured cells with the crop of the drawing and correction history, dialogue one question at a time, 45 s presentation chapter.

Tests: `tests/test_m14_{repair,title_join,readers,dxf_profile,ocr,ocr_logic,depth,redesign,intake,cli,studio}.py`.

## 2. ref_10 (tests/reference/ref_10_profil_universel.yaml), item by item
Validator: **ref_10 25 / 25 green (100 %)**, 0 fail, 1 info (shape item). Removed from `PENDING_REFS`.

| Block | Item | Expected = engine | Result |
|---|---|---|---|
| reading_repair | projet_from_tn_minus_ecart | 575.18 | GREEN |
| reading_repair | abscisse_from_partial_distance | 1302.76 | GREEN |
| reading_repair | disagreement_goes_to_review | review | GREEN |
| reading_repair | rounding_accepted | confirmed | GREEN |
| sheet_join | joined_points_kept_once | 1 | GREEN |
| sheet_join | mismatch_at_joint_is_failure | failure raised | GREEN |
| title_parsing | refoulement | refoulement, DE 160, PN 20 | GREEN |
| title_parsing | distribution | gravity, DE 90, PN 10 | GREEN |
| title_parsing | refoulement_never_takes_gravity_default | no TN + 30 m | GREEN |
| depth_review_mound | depths_m | [1.6, 1.5, 4.4, 1.3, 1.2] | GREEN |
| depth_review_mound | warn_points_above_1_50 | [1, 3] | GREEN |
| depth_review_mound | max_points_above_2_00 | [3] | GREEN |
| depth_review_mound | slope_warnings | [] | GREEN |
| depth_review_mound | excess_area_m2 | 190.0 | GREEN |
| depth_review_mound | excess_volume_m3 | 114.0 | GREEN |
| redesign_already_optimal | optimised_projet_m | [98.4, 98.5, 98.6, 98.7, 98.8] | GREEN |
| redesign_already_optimal | message | already_optimal | GREEN |
| redesign_already_optimal | variant_B_proposed | shape: −109.5 m³, +1 ventouse (P3), +1 vidange | INFO |
| redesign_saves_volume | optimised_projet_m | [99.0, 100.3, 100.8, 101.8] | GREEN |
| redesign_saves_volume | depths_after_m | [2.0, 1.2, 1.2, 1.2] | GREEN |
| redesign_saves_volume | excess_area_before_m2 / after_m2 | 400 / 40 | GREEN (2 items) |
| redesign_saves_volume | volume_saved_m3 | 216.0 | GREEN |
| redesign_saves_volume | hydraulic_checks_rerun | done | GREEN |
| flat_stretch | slope_warnings | [[0,1],[1,2]] | GREEN |
| units | flow_m3h_detected | 20 m³/h = 5.5556 L/s | GREEN |

ref_01 to ref_09: unchanged (validate PASS, 0 exact RED).

## 3. ref_10b (tests/reference/ref_10b_guattar_pl1.yaml, private): reading result cell by cell = NOT RUN
- **The 12 `reading` items are grey and NOT RUN** (profiles_found, pl1_points, pl1_identical_to_truth, pl1_first, pl1_joint_P45, pl1_P60, pl1_last, pl1_title, pl1_equipment_ventouses_points, pl1_start_end, pl2_title, pl3_title). Reasons: (a) Tesseract is not installed (not on PATH, not in `C:\Program Files\Tesseract-OCR`); (b) the test and the registry look for `data/real/guattar/PROFIL_ABD_FINAL.pdf` (underscores). A file named `PROFIL ABD FINAL.pdf` (spaces; 1 page, 640 kB, no text layer = strokes) does exist in `data/real/guattar/` and `data/real/pl_pdf/`, but it was not renamed or used: without an OCR engine nothing could be read from it anyway.
- Consequence: **the accuracy of the OCR on the real drawing is UNKNOWN.** The acceptance criterion of the spec (PL1 identical to the hand reading, ≤ 5 review cells, ventouses P18/P37/P60 per the yaml) has not been checked. The OCR tests use a fake engine fed from the truth; the real-Tesseract tests (generated PDF; private PDF) are written and skipped with a French reason.
- The 8 depth items and `redesign_pl1` of ref_10b (computed from the hand-read CSV) **are green**: ref_10b = 8 OK, 0 FAIL, 12 NOT-IMPL (grey), 1 INFO (42 %).
- `PENDING_REFS` in `tests/test_references.py` now holds **only `ref_10b_guattar_pl1`** (with a comment): the private no-grey rule (ref_05 / ref_06: data present ⇒ no grey item) cannot be met for the reading block without the OCR. When the engineer installs Tesseract and the PDF is found, empty it and add ref_10b to `test_private_references_have_no_grey_item`.

## 4. Depth review of PL1 (hand-read CSV, 73 points, L = 1983.07 m, DE160 PEHD PN20, refoulement)
Rules (config/profile_rules.yaml, DEMO): depth_min 0.80 m, target 1.20 m, warn 1.50 m, max 2.00 m, slope min 0.20 % rising / 0.40 % falling, trench 0.60 m, price 12 TND/m³ (DEMO).

| Value | Result | ref_10b expected |
|---|---|---|
| Mean depth (length-weighted) | 1.430 m | 1.43 |
| Max / min depth | 2.53 m (P60) / 1.07 m | |
| Points above 1.50 m | 25 of 73 | 25 |
| Points above 2.00 m | P60 (2.53), P72, P73 | [60, 72, 73] |
| Excess area above 1.20 m | 475.6 m² | 475.6 |
| Excess volume (0.60 m wide) | 285.36 m³ = 3424 TND (DEMO price) | 285.36 |
| High points (projet) | P20, P37, P60 | [20, 37, 60] |
| Low points | P2, P31, P39, P62 | [2, 31, 39, 62] |
| Almost flat stretches | P1-P4 (25 m) and P20-P31 (310 m); 371 m flat in all | |

## 5. Optimised line of PL1 (proposal, never adopted)
Start and end points fixed (no fonçage label in the meta). Variant A keeps the direction of every segment:
- Volume saved: **127.6 m³** (excess 285.4 → 157.8 m³; 1531 TND, DEMO price). Max depth 2.53 → 2.43 m, mean 1.43 → 1.33 m, minimum depth now 1.20 m.
- Hydraulics re-run: conforming before and after (P_stat max 5.59 bar, PN 20 enough).
- The cover work is real where the drawn line was deep: P13-P16, P56-P58, P60 (raised by 1.33 m, 2.53 → 1.20 m), P63-P66, P70-P72 (raised 0.3-0.85 m).
- **New equipment (M10 proposals): 5 → 7**: ventouse P20 and vidange P31 appear. **P22-P31 are DEEPENED** (P22 −0.27 m, P27 −0.76 m, P31 −1.15 m: depth 1.52 → 2.43 m), so P28-P31 exceed 2.00 m and are flagged.
- **Why (investigated, honest explanation).** The drawn P20-P31 stretch is almost flat (575.22 → 575.08 m over 310 m, 0.03-0.07 %) and each of its segments is falling in the drawing. Variant A keeps the direction of every segment and imposes the minimum falling slope of 0.40 % on it. With the ground itself flat (TN 576.3-576.5 m) the only way to fall 0.40 % over 310 m (≈ 1.2 m) is to go deeper, down to P31, which is also a low point and a pinned direction change (the line rises again after P31). The optimiser trades this local deepening against the savings elsewhere, so the total is still −127.6 m³, but this stretch is worse than the drawing. The two extra equipments come from the same cause: the drawn P20 (high) and P31 (low) had prominences under the M10 threshold (P20: 0.14 m < 0.16 m), so M10 proposed nothing; once the slope is imposed, P20 / P31 become a real hump and a real pit and M10 now proposes a ventouse and a vidange there (the P20 ventouse also matches the ventouse drawn at P18, ±60 m: 3 of 3 drawn ventouses found after, 2 of 3 before). So these are a **consequence of the slope rule, not a defect found on the drawing**. Whether the slope 0.40 % on a refoulement (DEMO value from the spec table) is required on this stretch is exactly what the engineer must decide. (Not tested here: a lower slope limit for this stretch.)
- **Variant B** (reverse the direction of P27-P32, shown apart): saves **195.7 m³** vs the drawing (68.1 m³ more than A), max depth 2.20 m, **+1 vidange (P27), vidange P31 removed**, excavation saved 2348 TND, equipment 1800 TND, **net gain +548 TND** (DEMO prices, to discuss). It is the better answer for this stretch.
- Not solved: P2-P3 stays level (a level segment is kept level, flagged), M10 flat length 772 → 691 m.

## 6. M10 results of PL1 with DEMO values (`python -m hydra_etudes profil data/real/guattar/PL1_guattar_messiouta_refoulement.csv`)
Values used (none given by the owner, all DEMO « à confirmer », listed in the command output): **Q = 7.27 L/s** (design velocity 0.6 m/s), **H0 = 626.05 m** (highest TN 601.05 + 25 m, never the gravity TN + 30 m), **pump stop 2 s** (HMT not given). Pipe PE100 SDR9, Di 124.2 mm. Level reference = axis (to confirm).
- Checks: **9 / 9 satisfied** with these DEMO values. Head loss 6.01 m (Colebrook; EPANET cross-check 0.46 %). P_stat max 4.99 bar (P2), P dynamic at P73 21.2 m.
- Water hammer (2 s stop): ΔH Joukowsky 23.5 m (celerity 384.5 m/s), P max 7.94 bar < PN 20, P min −2.33 m above the cavitation limit −7.2 m; critical time 2L/a = 10.3 s; PN 10 also checked ok.
- Equipment (M10): 3 ventouses drawn (P18, P37, P60), 2 found (P37, P60), P18 not proposed; 2 vidanges proposed to examine (P39, P62), none drawn.
- Quantities (DEMO prices): 2082 m of tube ordered, 1916 m³ excavation, 3 ventouses + 2 vidanges, total 198 821 TND.
- These values differ from the older private note `RESULTATS_APP.md` (Q = 10 L/s, H0 = 621.3 m, 7/9 checks with cavitation) because the inputs differ; the earlier run used Q 10 L/s and a gravity-style head, this one does not.
- Files: `outputs/profil-pl1-guattar-messiouta-refoulement/pl1-guattar-messiouta-refoulement/` (profil_en_long.dxf, etude_adduction.xlsx, note_adduction.docx, profil_piezometrique.png, trace.json, results.json, profondeur.json, …_NOM.inp).
- Demo CSV (`data/demo/DEMO_profil_synthetique.csv`): gravity assumed (type not given), max depth 1.62 m, mean 1.13 m, 27.2 m³ excess; optimised −25.3 m³ (304 TND), max depth 1.33 m; 8 of 9 checks, water-hammer cavitation not verified with the DEMO instantaneous closure (minimum closure 17 s); 4 DEMO items listed.

## 7. Tests, runtime
| Run | Result |
|---|---|
| `pytest -n auto -q -m "not timing"` (incl. slow) | **1352 passed, 2 skipped**, 240 s |
| `pytest -q -m timing` | **11 passed**, 51 s |
| `python -m hydra_etudes validate` | **PASS, 0 exact RED**; ref_10 25/25; ref_10b 8 OK, 0 FAIL, 12 grey (OCR); 27 s |
| `python -m hydra_etudes demo` | 1147 steps, 119 checks, 0 fail, raft 8.45 m, 5.8 s (11 s with imports) |
| `profil` DEMO CSV | calculation 1.4 s (7.3 s with imports) |
| `profil` PL1 CSV | calculation 1.6 s (7.4 s with imports) |
The 2 skipped tests are the real-Tesseract tests (generated PDF; private PDF): Tesseract missing. Earlier steps noted two unreproduced flaky reruns under load (one `test_references` item, one xdist collection error); both full runs here were clean.

## 8. What the engineer must confirm
1. Every DEMO value (config/profile_rules.yaml, profile_intake.yaml, network_costs.yaml prices): depth min / target / warn / max, minimum slopes (the 0.40 % falling rule on a refoulement), trench width, prices.
2. What « projet » means on the drawing (axis or invert); depth = TN − projet depends on it.
3. For PL1: pump head or discharge level, the flow Q, the stop time (the 9 / 9 verdict rests on DEMO values).
4. The optimised line and variant B (proposals only): especially P22-P31 and the P20 ventouse / P31 vidange; the choice between A and B.
5. Every red or blue cell after an OCR reading, against the crop of the drawing.
6. Ventouse P18 (drawn) not proposed by M10; vidanges P39 / P62 (proposed, not drawn).

## 9. How to run (PowerShell, in the project folder)
```
.venv\Scripts\python -m hydra_etudes profil <file.csv|xlsx|pdf|dxf|dwg> [--answers answers.yaml] [--accept-review] [--no-save]
.venv\Scripts\python -m hydra_etudes studio        # group « Profil en long »
.venv\Scripts\python -m hydra_etudes validate
```
Output: `outputs/profil-<file>/<PL>/`. A red cell stops the run (exit 2) unless `--accept-review`. For stroke PDFs install Tesseract (UB-Mannheim, `C:\Program Files\Tesseract-OCR`) and the `[ocr]` extra.

## 10. Known limits
- **OCR never run on the real PDF** (no Tesseract here); accuracy UNKNOWN. The layout assumptions (text beside the tick, label cells horizontal, ticks ≥ 0.6 row high, title strip below the table) come from the spec and the DXF case, and will need tuning in `config/profile_import.yaml` section `ocr:`.
- **DWG converter only mocked**; no DWG parser in HYDRA; no real profile DXF available (tested on a synthetic drawing built with ezdxf).
- **Multi-PL**: tested by synthesis only (two runs); no real multi-profile file was read end to end.
- The Présentation chapter and drag and drop of a real file were not checked in the browser (tests only); the rest of the Studio was.
- The optimiser keeps the segment directions (variant A) and can deepen almost-flat stretches (section 5); the flagged result is shown, not hidden.
- All thresholds and prices are DEMO.
