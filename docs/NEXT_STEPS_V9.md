# NEXT STEPS V9: "Importer un profil en long" (drop the drawing → check what was read → all calculations → depth review)

## What you get at the end
In the Studio you **drop a profil en long drawing** (PDF, DXF, DWG, CSV or Excel). The app:
1. finds every profile in the file (PL 1 on 2 sheets, PL 2, PL 3...), even when the PDF has **no real text**
   (your PROFIL_ABD_FINAL.pdf: the text is drawn as lines),
2. shows you what it read, value by value, with the piece of the drawing next to it; red cells must be checked,
3. asks only what the drawing does not give (pump head and flow for a refoulement, H0 and flow for gravity),
4. runs **all the calculations** of M10: pressures, PN, ventouses / vidanges (compared with the drawing),
   water hammer, quantities, DXF, Excel, Word note,
5. **NEW: depth and slope review**: where the pipe is too deep (> 1.50 m, > 2.00 m), the extra excavation in m³
   and cost, the almost flat stretches, and an **optimised pipe line** that digs less (proposal only).

---

## 1. Before you start (10 min, beginner steps)
1. Unzip `hydra-pack-v9.zip`. Rename the folder to `_pack_v9` and move it **inside** `hydra-etudes`
   → `hydra-etudes\_pack_v9\`.
2. Put your drawing here (create the folders if needed):
   `hydra-etudes\data\real\guattar\PROFIL_ABD_FINAL.pdf`
   (`data\real\` is private: it never goes to GitHub.)
3. Install Tesseract (free text reader, needed for PDFs without text):
   - **Windows**: search "Tesseract UB Mannheim", download the 64-bit installer, install with the default
     options. Then in PowerShell: `& "C:\Program Files\Tesseract-OCR\tesseract.exe" --version` must print a version.
   - **Linux**: `sudo apt install tesseract-ocr`
   If you skip this, everything else still works; only the "PDF without text" reader will ask you to install it.
4. (Optional) DWG files: install the free **ODA File Converter**. Without it, export DWG → DXF or PDF from AutoCAD.
5. Keep Ollama open (for the assistant), as in V8.

## 2. Start the automatic run
1. VS Code in `hydra-etudes` → terminal → `claude`.
2. `/model` → **Sonnet**.
3. **Shift+Tab** until "auto-accept edits".
4. Paste the prompt of section 3 once. Answer "Yes, and don't ask again" for pytest / python / git / pip.
5. If it stops (limit): wait, new session, paste the prompt of section 4.

## 3. Orchestrator prompt (paste once)
```
You are the orchestrator for pack V9 "Importer un profil en long" (module m14_profil). Work automatically, step by step, without waiting for me.

PHASE 0 SETUP:
- copy _pack_v9/docs/* -> docs/ ; _pack_v9/tests/reference/ref_10_profil_universel.yaml -> tests/reference/ ; _pack_v9/NEXT_STEPS_V9.md -> docs/.
- PRIVATE (never commit): copy _pack_v9/private/guattar/* -> data/real/guattar/ ; _pack_v9/private/ref_10b_guattar_pl1.yaml -> tests/reference/. Add to .gitignore: "_pack_v9/" and "tests/reference/ref_10b_guattar_pl1.yaml". Check data/real/guattar/PROFIL_ABD_FINAL.pdf exists (if not: private tests skip with a reason, continue).
- CLAUDE.md "Allowed libraries": add scipy, pypdfium2, pytesseract, Pillow (owner approval = this pack), and pyshp, pyproj (already used since V8). pyproject: optional extra [ocr] = pypdfium2, pytesseract, Pillow; scipy as a normal dependency if not already pulled by wntr.
- Check Tesseract: run "tesseract --version" (Windows: also C:\Program Files\Tesseract-OCR\tesseract.exe). Record found / not found in docs/RUN_LOG.md. Not found = tests marked "ocr" skip with a reason; never fail the suite for it.
- pytest green, commit "V9 setup", push. Privacy check before every commit: nothing from data/real (except chaamba), no *.pdf/*.dwg/*.dxf of the client, no ref_10b, no keys.

Then execute these steps, each in its own sub-agent, never two in parallel. Give each sub-agent only its step text + "Read CLAUDE.md, docs/PROGRESS.md and docs/spec_M14_import_profil.md (only the sections named)". Reuse M10 (pdf_import, profile, equipment, hydraulics, water_hammer, quantities, drawing, workbook, note) and the M12 assistant / number guard: never duplicate a formula. No GPL code copied from anywhere.
STEP P1 Model + simple readers (spec §1 rows 1-2, §1 multi-sheet): package m14_profil; ReadProfile (points, per-value confidence + source_box, sheet info, title data, equipment labels, reading_report); CSV/XLSX reader; wrapper of m10_reseau.pdf_import; title parsing (type refoulement / gravity, DE, PN, PL number, feuille a/b, from/to P.K, plan de comparaison); sheet grouping + join with the repeated point checked; repair rules (spec §2.5). Writes <name>.csv + <name>.meta.json like import-pl. Adapters ref_10 reading_repair, sheet_join, title_parsing.
STEP P2 DXF profile drawing + DWG (spec §1 rows 3-4): reader of the guitar table from TEXT/MTEXT/ATTRIB (rows by French labels, columns by vertical ticks, rotated texts), equipment labels above the table; DWG through an external converter if configured in config/profile_import.yaml, else the French export message. Tests with a synthetic profile-drawing DXF created in the test with ezdxf (2 sheets, rotated texts).
STEP P3 OCR reader for PDFs without text (spec §2): render region at >= 1200 dpi of the page (pypdfium2), grid from image lines, cell crops rotated -90 deg, per-cell tesseract with whitelist, repair with TN - ecart and partial distances, review flags, labels above the table. Public test: a stroke-text PDF generated in the test (matplotlib TextPath, rotated, overlapping values). Private test ref_10b reading: PL1 identical to data/real/guattar/PL1_guattar_messiouta_refoulement.csv with <= 5 review cells, 3 profiles found, ventouses 18/37/60. If after 3 attempts the private test is not identical, keep the best version, list the wrong cells in RUN_LOG and continue (do NOT weaken the test).
STEP P4 Depth and slope review (spec §6.1): config/profile_rules.yaml (DEMO, commented), depth classes, flat stretches by pipe type, excess area / volume / cost (trapezoid), high and low points; every value a CalcStep with its formula. Adapters ref_10 depth_review_mound, flat_stretch; private ref_10b depth_review_pl1.
STEP P5 Optimised line (spec §6.2): linear programme with scipy.optimize.linprog, keep directions, fixed points (start, end, fonçage/crossings, user pins), lower bound max(depth_min, depth_target); variant B allowing direction changes where depth > depth_max with each new high/low point priced (ventouse/vidange + chamber); M10 checks re-run on the new line; message "already_optimal". Adapters ref_10 redesign_already_optimal, redesign_saves_volume.
STEP P6 Project data + full run (spec §4, §5): intake questions by pipe type (refoulement: HMT or manometric level, Q with unit check m3/h vs L/s, pump stop time or unknown -> DEMO flagged; gravity: H0, Q, closure time); answers saved in config/network_scenarios.yaml profiles.<name> with origin owner/user; a refoulement never uses the gravity default TN + 30 m. CLI: python -m hydra_etudes profil <file> [--answers answers.yaml] -> outputs/profil-<name>/ per PL: everything of M10 + Excel sheet "Profondeur et pente" + DXF layer PROJET_OPTIMISE + note chapter "Profondeur, pentes et ligne optimisée"; synthesis Excel when several PLs. Adapter ref_10 units and refoulement_never_takes_gravity_default.
STEP P7 Studio group "Profil en long" (spec §3, §7): Importer (drag and drop, progress, profiles found, table with green/blue/red cells, click a cell = crop of the drawing + correction field, small plot, "Valider la lecture" only when no red cell), Données du projet (assistant, one question at a time, provider · model shown), Profil (drawing equipment vs proposed), Profondeur & pente (colours by depth class, flat stretches, optimised line before/after, m3 and TND saved), Pression & PN, Coup de bélier, Quantités & coût, Livrables. Presentation chapter 45 s. Same style as M13.
STEP P8 Review: run everything; write docs/RUN_REPORT_V9.md: what was built; ref_10 item by item; ref_10b (if the PDF is present): reading result cell by cell (identical / repaired / review), the 3 profiles, depth review of PL1, optimised line of PL1 (volume saved, new depths, any new equipment), the M10 results of PL1 with the DEMO / owner values used; time to read the PDF; what the engineer must confirm; how to run.

AFTER EACH STEP (you check): pytest ; python -m hydra_etudes validate ; python -m hydra_etudes demo ; from P6: python -m hydra_etudes profil data/demo/DEMO_profil_synthetique.csv (and, if present, python -m hydra_etudes profil data/real/guattar/PROFIL_ABD_FINAL.pdf). GREEN -> privacy check -> commit "<step>" + push. RED -> new sub-agent "fix only this", max 3 attempts, then write docs/RUN_LOG.md and STOP. Append every step to docs/RUN_LOG.md.

HARD RULES: never modify tests/reference/*.yaml or data/real/*; never weaken tests; ref_01-09 results must not change unless a step explains why; DEMO values only in config with comments; the AI never produces a result number and never "reads" a drawing value (reading = parsers + OCR + rules, checked by the user); the optimised line is a proposal, never adopted automatically; French outputs; PROTOTYPE label; never print or store an API key.
At the end tell me in 10 lines: what works, PL1 read from the PDF (identical or not), the depth review and optimised line of PL1, and the commands to see it.
```

## 4. Resume prompt (if it stops)
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS_V9.md and docs/RUN_LOG.md. Continue the V9 orchestration from the first phase/step not marked GREEN (PHASE 0, then P1 to P8) with exactly the same rules.
```

## 5. See the result
```
python -m hydra_etudes profil data/real/guattar/PROFIL_ABD_FINAL.pdf
python -m hydra_etudes studio
```
In the Studio → **Profil en long**:
1. **Importer**: drop the PDF. Wait for "3 profils trouvés". Open PL 1: check the red cells (click = the drawing piece), then "Valider la lecture".
2. **Données du projet**: answer the assistant: pump head (HMT) of the SR Ouled Chaieb, flow, pump stop time. Say "je ne sais pas" if unknown: the app uses DEMO values and marks them "à confirmer".
3. **Profil**: the drawing's ventouses (P18, P37, P60) next to the ones HYDRA proposes.
4. **Profondeur & pente**: the deep points (P60 2.53 m, P72, P73), the flat stretch P20–P31, and the optimised line with the m³ saved.
5. **Livrables**: Word note, Excel, DXF (with the layer PROJET_OPTIMISE), EPANET.

## 6. Honest limits
- Reading a PDF without text is OCR: it can misread. That is why every value is checked by the table's own
  rules and the red cells must be confirmed by you. A PDF plotted from AutoCAD with `PDFSHX = 1`, or a DXF, is
  always more reliable than an online-converted PDF.
- Depth limits (1.20 / 1.50 / 2.00 m), minimum slopes (0.20 % / 0.40 %), trench width and prices are DEMO:
  the engineer fixes them. A deep point is sometimes intentional (keeping the pipe straight under a mound avoids
  an extra ventouse): the app shows the trade-off, the engineer decides.
- What "projet" means on the drawing (pipe axis or top of pipe) must be confirmed; it changes the cover by D/2.
- Pump head, flow and pump stop time are not on the drawing: without the owner's values, pressures, PN and
  water hammer are examples, not conclusions.
