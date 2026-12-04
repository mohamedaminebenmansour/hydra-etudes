# NEXT STEPS V5: real network module (profils en long), automatic run

## 0. What you'll get
For each of your PL profiles (PDF from Covadis), the engine will:
- read the PDF automatically (all points, TN, projet, distances, depths, equipment points);
- calculate the hydraulics (head loss, grade line, static and dynamic pressures, PN check), water hammer, ventouses and vidanges;
- compare its proposals with what is on the real drawing;
- produce a DXF profile like PL-07 (opens in AutoCAD), Excel tables, an EPANET file and a note chapter;
- show everything in the Studio with animations.

---

## 1. Put the files in place (10 min, follow exactly)

### 1.1 Unzip
Right-click `hydra-pack-v5.zip` → **Extract All** → you get a folder `hydra-pack-v5`.

### 1.2 Copy into your project
Open two file-explorer windows: `hydra-pack-v5` and your project `hydra-etudes`.

| Copy this (from hydra-pack-v5) | To here (in hydra-etudes) |
|---|---|
| `NEXT_STEPS_V5.md` | `docs\` |
| `docs\TUNISIE_CONTEXTE.md` | `docs\` |
| `docs\spec_M10_reseau.md` | `docs\` |
| `docs\spec_studio_reseau.md` | `docs\` |
| `tests\reference\ref_05_zaghdoud_pl07.yaml` | `tests\reference\` |
| `tests\reference\ref_06_pehd_pv.yaml` | `tests\reference\` |
| `tests\reference\SOURCES_TUNISIE.md` | `tests\reference\` |
| `tools\parse_pl_pdf_reference.py` | `tools\` (create the folder `tools`) |
| `data\real\zaghdoud_pl07_profile.csv` | `data\real\` (create `data`, then `real` inside) |

### 1.3 Put ALL your PL PDFs in one folder
Create the folder `hydra-etudes\data\real\pl_pdf\` and copy **all your profile PDFs** there (PL-01, PL-02, … PL-07 …).
Rename them simply if possible: `PL-01.pdf`, `PL-02.pdf`, … (no spaces).
Optional: put the PV de réception PDFs in `hydra-etudes\data\real\pv\`.

### 1.4 Protect the private data BEFORE any commit (2 min)
Your repo is public, so the real documents must never go to GitHub.
1. In VS Code, open the file `.gitignore` at the root of `hydra-etudes` (create it if missing).
2. Add these lines at the end and save:
```
# private client data (never on GitHub)
data/real/
tests/reference/ref_05_zaghdoud_pl07.yaml
tests/reference/ref_06_pehd_pv.yaml
*.pdf
outputs/reseau-*/
```
3. Check it works: in the terminal type `git status`. You must **NOT** see `data/real` or `ref_05` / `ref_06` or any `.pdf` in the list. If you see them, the `.gitignore` lines are wrong: tell me.
4. Then:
```
git add -A
git commit -m "pack v5 specs + gitignore for private data"
git push
```

---

## 2. Start the automatic run (like last time)
1. VS Code in `hydra-etudes` → terminal → `claude`.
2. **Shift+Tab** until you see **"auto-accept edits"**.
3. Paste the prompt of section 3 (once).
4. When it asks permission for `pytest`, `python`, `pip`, `git`: choose **"Yes, and don't ask again"**.
5. Leave it running. You can follow progress in `docs\RUN_LOG.md` and the Agent map.
6. If it stops (usage limit or error): wait, open a new session, paste the resume prompt (section 4).

---

## 3. Orchestrator prompt (paste once)
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS_V5.md, docs/TUNISIE_CONTEXTE.md. You are the orchestrator: build the network module M10 (docs/spec_M10_reseau.md) and its Studio views (docs/spec_studio_reseau.md), step by step, each step in its own sub-agent (Task/Agent tool), never two in parallel. Give each sub-agent only its step text + "Read CLAUDE.md and docs/PROGRESS.md first, then only the files named".

PRIVATE DATA: data/real/ (PDFs, CSV), tests/reference/ref_05*.yaml and ref_06*.yaml are private and gitignored. Before EVERY commit run `git status --porcelain` and abort the commit if any of them (or any .pdf) appears. The validator must skip a reference whose data file is missing (status "SKIPPED – données privées absentes") so clones without the data still pass.

STEP R1 Data + pipes: spec §1-2. Package m10_reseau: profile loader (CSV format of data/real/zaghdoud_pl07_profile.csv, validation, depth consistency), config/pipes.yaml PE100 SDR11/SDR17 with e per DE (EN 12201-2, comment "à vérifier catalogue fournisseur"), PV reception checks. Adapters for ref_06 and ref_05 profile_geometry. Tests.
STEP R1b PDF import: turn tools/parse_pl_pdf_reference.py into m10_reseau/pdf_import.py (pypdf, same logic: main bands per sheet, separately printed points, PK order check with correction prev PK + partial distance FLAGGED in source_note, depth consistency flag; also read from the PDF: title line e.g. "ADDUCTION PEHD DE 160 PN 16", "A partir du X vers Y", sheet count, equipment words Ventouse/Vidange per sheet, ouvrages OSS/OSD/BC names). Test: parsing data/real/pl_pdf/PL-07*.pdf (if present) gives exactly data/real/zaghdoud_pl07_profile.csv (235 points, point 125 corrected to 3302 with a note); skip if the PDF is absent. CLI: `python -m hydra_etudes import-pl data/real/pl_pdf/` converts every PDF to data/real/profiles/<name>.csv + data/real/profiles/<name>.meta.json and prints a table (file, points, length, DE/PN, flags). Never stop on one bad PDF: log it and continue.
STEP R2 Hydraulics: spec §3. Colebrook + Swamee-Jain + Hazen-Williams, HGL, static/dynamic pressures, checks, PN/BC proposal, scenarios in config/network_scenarios.yaml (DEMO: H0 452 m, Q 8 L/s, "à confirmer avec le maître d'ouvrage"; per-profile override by name), WNTR model and EPANET cross-check < 1 %. Adapters ref_05 hydraulics_demo_scenario. Every value a CalcStep.
STEP R3 Geometry + equipment: spec §4-5. Slopes, RAMPE/PENTE blocks, min slope and cover checks (remarks), ventouse/vidange detection (thresholds in config/network_criteria.yaml), comparison with real equipment (recall, matches, extras). Adapters ref_05 slope_blocks_sample and equipment_real (min_recall 0.8). If recall < 0.8, tune only config thresholds, explain in RUN_LOG.
STEP R4 Water hammer + quantities: spec §6-7. Adapters ref_05 water_hammer_demo. Quantities with DEMO prices TND.
STEP R5 Outputs: spec §8. DXF profil en long like PL-07 (1/1000 x 1/100, PC per sheet, ~300-350 m per sheet, bands, slope blocks, legend, cartouche, HGL added, French labels from config), Excel, .inp, note chapter "Étude de l'adduction". CLI: `python -m hydra_etudes reseau <profile.csv>` -> outputs/reseau-<name>/. Test: DXF for PL-07 has 20±3 sheets and all bands; every CalcStep id in the docx.
STEP R5b Batch: `python -m hydra_etudes reseau-batch data/real/profiles/` runs R2-R5 on every profile, writes outputs/reseau-<name>/ for each and outputs/reseau-synthese.xlsx (one row per PL: length, DE/PN, z min/max, P_stat max, P_dyn min, PN OK, equipment real vs proposed, recall, flags, run time). One failing profile must not stop the batch.
STEP R6 Studio: docs/spec_studio_reseau.md. API + views Profil en long (real vs proposed toggle, mise en eau animation, Q/H0 sliders from a precomputed grid), Hydraulique adduction, Équipements, Coup de bélier, Carte (Leaflet/OSM placeholder without coordinates), Livrables réseau, plus a profile selector listing all imported PLs and the synthesis table. Presentation mode: add a 1-minute network chapter.
STEP R7 DXF import: read a Covadis/AutoCAD DXF (3D polyline or points with Z, optional block attributes) into the same profile format, EPSG 22332 or 22391 with pyproj for the map. Round-trip test with a DXF generated from the CSV. Document DWG -> DXF with ODA File Converter in README.
STEP R8 Review: run everything (all PLs); write docs/RUN_REPORT_RESEAU.md: what was built, ref_05/ref_06 results, the synthesis of all PLs, equipment recall and differences vs the real drawings, flags found in the PDFs (typos like point 125), what must be confirmed with the owner (H0, Q, real note), how to run.

AFTER EACH STEP (you check, not the sub-agent): pytest ; python -m hydra_etudes validate ; python -m hydra_etudes demo ; from R1b: python -m hydra_etudes import-pl data/real/pl_pdf/ ; from R5: python -m hydra_etudes reseau data/real/zaghdoud_pl07_profile.csv ; from R5b: python -m hydra_etudes reseau-batch data/real/profiles/. GREEN = all pass -> privacy check (git status) -> git add -A, git commit -m "<step>", git push. RED -> one new sub-agent with only the failing output, "fix only this", max 3 attempts; still red -> write in docs/RUN_LOG.md and STOP.
Append each step to docs/RUN_LOG.md (status, tests, validation summary, key numbers, files changed, 3-line summary).

HARD RULES: never modify tests/reference/*.yaml or anything in data/real/ except data/real/profiles/ (generated); never weaken or delete tests; never change existing engine formulas outside M10; DEMO values only in config with comments; never commit private data, PDFs or secrets; PROTOTYPE – NOT FOR CONSTRUCTION; French labels in outputs.
```

## 4. Resume prompt (if it stops)
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS_V5.md and docs/RUN_LOG.md. Continue the orchestration of NEXT_STEPS_V5 section 3 from the first step not marked GREEN in RUN_LOG.md, with exactly the same rules (privacy check before every commit).
```

---

## 5. When it's finished: how to look at the results
In the VS Code terminal (inside `hydra-etudes`):
```
python -m hydra_etudes import-pl data/real/pl_pdf/
python -m hydra_etudes reseau-batch data/real/profiles/
python -m hydra_etudes studio
```
1. Open `outputs\reseau-synthese.xlsx`: one line per PL, with the checks.
2. In the Studio (browser): **Réseau → Profil en long**, choose a PL in the list, toggle **"Réel vs Proposé"** to compare with SIGAT's real drawing, and move the **Q** slider.
3. Open `outputs\reseau-zaghdoud-pl07\` → the `.dxf` in AutoCAD (or the free **DWG TrueView**) and compare sheet 01 with page 3 of the real PDF.
4. Open the `.inp` in **EPANET 2.2** (free, US EPA) to see the same pipe in real EPANET.
5. `git push` and tell me. Only code goes to GitHub, not your data. I'll check the code; for the results, send me `docs\RUN_REPORT_RESEAU.md` and `outputs\reseau-synthese.xlsx`.

## 6. Ask the owner (to make it 100 % real)
The hydraulic note of Zaghdoud (real flow Q and upstream level for each pipe), the DWG files (with coordinates), and the pressure test reports. See docs/TUNISIE_CONTEXTE.md §6.
