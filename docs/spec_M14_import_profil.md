# spec_M14 — « Importer un profil en long » : any drawing → checked profile → all calculations

PROTOTYPE – NOT FOR CONSTRUCTION. Every threshold below marked DEMO is « à confirmer » by an engineer.

## 0. Goal in one sentence
The user drops a drawing (PDF, DXF, DWG, CSV, Excel) in the Studio; HYDRA reads every profil en long in it,
shows what it read for review, asks only the missing project data, runs the complete M10 study of each pipe,
and adds a new **depth and slope review** with an **optimised pipe line** that reduces excavation.

Real case that motivates it (private, `data/real/guattar/`): `PROFIL_ABD_FINAL.pdf`, project « Extension AEP
Guattar Messiouta » (El Alaa, Kairouan), 4 sheets, 3 profiles: PL 1 refoulement DE160 PEHD PN20 (P01–P73,
2 sheets, 1 983 m), PL 2 distribution DE160 PN10 (P01–P34), PL 3 distribution DE90 PN10 (P1–P21).
The PDF was made by an online converter: **every character is drawn as line strokes** (SHX font), the PDF has
no text layer, so the existing `import-pl` (pypdf text) reads nothing.

## 1. Readers, tried in this order (package `m14_profil/readers/`)
Each reader returns the same object `ReadProfile` (points, sheet info, equipment labels, title data,
per-value `confidence` and `source_box` = page + rectangle of the value on the page image).

| # | Input | Reader | Notes |
|---|---|---|---|
| 1 | CSV / XLSX | `table.py` | columns of `data/demo/DEMO_profil_synthetique.csv`; XLSX first sheet, French headers accepted |
| 2 | PDF with text layer | existing `m10_reseau.pdf_import` | wrap it, do not rewrite it |
| 3 | DXF of a **profile drawing** (2D) | `dxf_profile.py` (new) | TEXT/MTEXT/ATTRIB of the guitar table; rows found by their French row labels (`Numéro de profils`, `Altitudes TN`, `Altitudes Projet`, `Ecarts Projet - TN`, `Abscisses`, `Distances partielles`); a value belongs to the column of the nearest vertical tick; rotated texts accepted |
| 4 | DWG | `dwg.py` | **no DWG parser in HYDRA**: call an external converter if the user installed one (path in `config/profile_import.yaml`: ODA File Converter, or `dwg2dxf` of LibreDWG run as a separate program), then reader 3. None installed → French message: « Exportez le DWG en DXF (AutoCAD : ENREGISTRER SOUS → DXF) ou en PDF avec PDFSHX = 1 ». |
| 5 | PDF **without text** (strokes) or scanned | `ocr.py` (new, optional extra `[ocr]`) | see §2 |

Multi-sheet / multi-profile: detect each sheet by its title block (`PROFIL EN LONG PL n`, `Feuille n° a/b`,
`DU P.K: Pxx AU P.K: Pyy`, `CONDUITE DE REFOULEMENT|DISTRIBUTION|ADDUCTION`, `DE… PEHD PN…`,
`Plan de Comparaison`), group the sheets of one PL, join them, and drop the point repeated at the joint
(P45 ends sheet 1/2 and starts 2/2) after checking its values are identical.

## 2. OCR reader for stroke PDFs (the hard part)
Libraries (owner approval in CLAUDE.md): `pypdfium2` (render, Apache/BSD), `pytesseract` + the Tesseract
program (Apache-2.0, installed by the user: Windows installer « UB-Mannheim », Linux `apt install tesseract-ocr`),
`Pillow`, `numpy`. Make them an optional extra; without them reader 5 says how to install, nothing crashes.

Method (learnt by reading this PDF by hand; it works):
1. Render only the useful region at high resolution: the guitar table and the band of labels above it,
   at an effective **≥ 1 200 dpi of the page** (the table is small on the sheet). Never OCR the full page.
2. Find the table grid from the image: long horizontal lines = row borders, short vertical ticks = one
   column per profile. Identify rows by OCR of the left label cells (fuzzy match to the 6 labels).
3. Values in the cells are written **vertically (bottom → top)**: rotate each cell crop by −90°.
4. OCR **cell by cell** with a whitelist `0123456789.-P` and a single-line mode. Never whole-page OCR
   (it gave unusable text on this PDF).
5. Neighbouring values **overlap** on this drawing (the last digit of the projet level is often hidden by
   the TN level). Repair with the table's own redundancy, never by guessing:
   - `projet = TN − écart` (tolerance 0.015 m: rounding of the drawing);
   - `abscisse(i) = abscisse(i−1) + distance partielle(i)` (tolerance 0.015 m);
   - point numbers strictly increasing by 1.
   A value is **confirmed** when two independent sources agree, **repaired** when one source is unreadable
   and the rule gives it (flag `repaired`), **to review** when sources disagree (flag `review`).
6. Labels above the table (rotated): `ouvrage de ventouse (projeté)`, `vidange`, `fonçage`, `coude 1/4`,
   `raccordement sur …`, `buse`, `gabion`: attach to the nearest profile column → `equipment` in meta.json.
7. Write `<name>.csv` + `<name>.meta.json` exactly as `import-pl` does (same columns, same meta keys), plus
   `reading_report` in meta: counts confirmed / repaired / review, and the list of review cells.

Acceptance on the private case: PL 1 read **identical** to `data/real/guattar/PL1_guattar_messiouta_refoulement.csv`
(hand reading, all 73 × 4 values) with at most 5 cells `review`; the 3 ventouses at P18, P37, P60.

## 3. Review screen before any calculation
Studio view « Importer » (new group « Profil en long », first view):
- drag-and-drop zone (PDF, DXF, DWG, CSV, XLSX); progress per sheet; list of profiles found;
- per profile: the table read, each cell coloured green (confirmed), blue (repaired), red (review);
  clicking a cell shows **the crop of the drawing** where it was read, next to the value; the user can type
  a correction (origin `user`, kept in history);
- a small profile plot (TN and projet) to compare by eye with the drawing;
- button « Valider la lecture » enabled only when no red cell is left.

## 4. Pipe type and the missing data (asked, never invented)
From the title: `REFOULEMENT` → pumped main; `DISTRIBUTION` / `ADDUCTION` → gravity.
The assistant asks only what the drawing cannot give, one question at a time (number guard of M12):
- refoulement: pump head at the start (HMT, m) or manometric level, flow Q (L/s or m³/h, unit checked),
  pump stop data for water hammer (closure / stop time, or « inconnu » → DEMO instantaneous, flagged);
- gravity: upstream level H0 (BC / reservoir water level), flow Q, closure time of the downstream valve.
Answers go to `config/network_scenarios.yaml` `profiles.<name>` with `origin: owner|user`. Unknown →
DEMO with the existing « à confirmer » wording. A refoulement never takes the gravity default
« TN + 30 m » (it gave a negative pressure at the end of PL 1).

## 5. All calculations (reuse M10, no new formula)
For each validated profile run the existing M10 study (`reseau`): steady state and static case, pressures,
PN check, ventouses / vidanges proposed and compared with the drawing (`equipment.compare`), slope blocks,
cover, water hammer (pump trip for a refoulement), quantities, DXF profile, Excel, Word note, EPANET file.
Then §6. CLI: `python -m hydra_etudes profil <file>` → `outputs/profil-<name>/` (one folder per PL + a
synthesis Excel when the file holds several PLs).

## 6. New: depth and slope review + optimised line (`m14_profil/depth.py`, `redesign.py`)
Why: on PL 1 the depth TN − projet is 1.43 m on average, above 1.50 m at 25 of 73 profiles and above 2.00 m at
P60 (2.53), P72 (2.05), P73 (2.20); a long stretch P20–P31 (~310 m) is almost flat (0.03–0.07 %).
Bureaux d'études and contractors dislike deep trenches (cost, safety) and flat refoulement stretches (air).

### 6.1 Checks (config `config/profile_rules.yaml`, all DEMO)
| Rule | DEMO value | Result |
|---|---|---|
| depth_min (cover) | 0.80 m | failure below |
| depth_target | 1.20 m | reference for excess volume |
| depth_warn | 1.50 m | warning above |
| depth_max | 2.00 m | strong warning above (trench support, cost) |
| slope_min rising (refoulement) | 0.20 % | warning below (air pockets) |
| slope_min falling | 0.40 % | warning below |
| trench_width | 0.60 m for DE ≤ 200 | for volumes |
Depth convention: `profondeur = TN − projet` exactly as the drawing's « Ecarts Projet − TN » row; the note
says what « projet » means on the drawing (axis / generatrix) is « à confirmer ».

Excess excavation above depth_target, trapezoid rule between profiles:
`A = Σ L_i × (max(0, d_i − d_t) + max(0, d_{i+1} − d_t)) / 2`, volume = A × trench_width, cost with the
price list (DEMO). Every value is a CalcStep.

### 6.2 Optimised line (proposal, never adopted automatically)
Linear programme (`scipy.optimize.linprog`): variables = projet levels z_i.
- maximise Σ L-weighted z (= minimise excavation) ;
- `TN_i − z_i ≥ max(depth_min, depth_target)` (the optimiser never goes up to the bare minimum cover);
  soft `TN_i − z_i ≤ depth_warn` (penalty);
- **keep the direction of every segment as drawn** (rising stays rising, falling stays falling) with its
  minimum slope: this keeps the high points (ventouses) and low points (vidanges) where they are;
- fixed points: start and end levels (connections), fonçage / crossing levels read on the drawing,
  any point the user pins.
Variant B (shown separately): direction may change where depth > depth_max; each new high / low point is
priced with one ventouse / vidange + chamber, so the user sees « −X m³ de déblai, +1 ventouse ».
Outputs: the line before / after on the profile (Studio + DXF layer `PROJET_OPTIMISE`), table per profile
(depth before / after), volume and cost saved, and the M10 hydraulic checks re-run on the new line.
If the drawn line is already optimal under the rules, say so (see ref_10 `already_optimal`).

## 7. Studio group « Profil en long » (views)
Importer → Données du projet (assistant) → Profil (TN, projet, equipment of the drawing vs proposed) →
Profondeur & pente (colours by depth class, flat stretches, optimised line, savings) → Pression & PN →
Coup de bélier → Quantités & coût → Livrables. Same style as M13, Assistant panel with the model shown.

## 8. Tests
- `tests/reference/ref_10_profil_universel.yaml` (public, synthetic) → adapters in the validator.
- Private, skipped when absent: `tests/reference/ref_10b_guattar_pl1.yaml` + `data/real/guattar/`.
- OCR test without private data: generate in the test a small PDF whose table text is drawn as strokes
  (matplotlib `TextPath` → PDF paths, rotated 90°, two values overlapping by one character), then read it.
- No test may need Tesseract when the `[ocr]` extra is absent: mark them `ocr` and skip with a reason.
