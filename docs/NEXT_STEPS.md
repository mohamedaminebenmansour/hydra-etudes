# NEXT STEPS: hydra-etudes (written after reading your GitHub repo, 3 Dec 2026)

## Where you are
✅ Modules M1–M9, design loop, pipeline, Word/Excel/DXF/EPANET outputs, Streamlit app, validator.
✅ 235 tests pass, references ref_01–ref_04 green, audit closed. Very good work.

## 3 problems to fix BEFORE showing anything to the owner

| # | Problem | Why it matters |
|---|---|---|
| 1 | **The `docs/` folder contains files from your other project** (AI-RULES.md, BORDEREAU-ANALYSIS.md, DEMO.md, MAP.md, SECURITY.md, TEST-*.md, `controle/`, `core/`) | Claude reads them and gets confused; they don't belong to this engine |
| 2 | **The demo says the tank is too small**: 2,500 inhabitants + 120 m³ fire reserve → 293 m³ needed, but the tank is 100 m³. The first thing the owner sees would be a red ✘ | Demo inputs don't match a 100 m³ tank |
| 3 | **Raft of 14.20 m diameter for a 100 m³ tank**. An engineer will laugh: a tower this size usually sits on a raft of roughly 7–10 m. Cause: ag = 0.15 g + rule "no uplift even under accidental earthquake" (e ≤ D/8 for ACC) | It destroys credibility in 5 seconds |

---

## Where to put this pack
1. Unzip `hydra-pack-v4.zip`.
2. Copy `NEXT_STEPS.md` → `hydra-etudes\docs\NEXT_STEPS.md`
3. Copy `spec_studio.md` → `hydra-etudes\docs\spec_studio.md`
4. In the terminal (inside `hydra-etudes`): `git add -A` then `git commit -m "add next steps + studio spec"`

Routine: **one session per step → check → commit → `/clear`**. 🅿 = plan mode (Shift+Tab).

---

## Step 1: clean the docs folder (no Claude needed)
In the VS Code terminal (PowerShell), inside `hydra-etudes`:
```
mkdir ..\hydra-docs-autre-projet
git mv docs\AI-RULES.md docs\BORDEREAU-ANALYSIS.md docs\DEMO.md docs\MAP.md docs\SECURITY.md docs\TEST-COMPTES.md docs\TEST-CONTROLE.md docs\TEST-ENTREPRISE.md docs\TEST-SIGNALEMENTS.md ..\hydra-docs-autre-projet\
```
If `git mv` refuses (outside the repo), do it by hand instead: in the file explorer, **cut** these files and the folders `docs\controle` and `docs\core` and paste them into your **main Hydra app** project (they belong there). Then:
```
git add -A
git commit -m "remove docs of the other project"
pytest
```
`pytest` must still show 235 passed.

---

## Step 2: make the demo realistic 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS.md (problems 2 and 3), config/ui_fr.yaml, config/hydraulics.yaml, config/foundation.yaml, config/seismic.yaml.
Goal: the default demo (100 m3 tank, 20 m) must be a realistic, consistent project an engineer would accept. Do not change engineering formulas; change only DEMO inputs/options in config, each with a comment "DEMO – to confirm by engineer".
1) Hydraulics: choose demo population and fire reserve so that the required volume is <= 100 m3 with a small margin (small rural village; fire reserve 0 or small, documented). Fix also the failing "fire level" check or explain why it fails.
2) Foundation: investigate why the raft reaches 14.20 m. Print for each combination: N, M, e, e/Dr, smax, smin, FS overturning, and which check governs each iteration. Then propose (DON'T apply yet) realistic DEMO options with their effect on Dr, e.g.:
   a) ACC combinations: allow partial uplift with EC7 effective area (uplift_allowed ACC true, core_ratio ACC 0.25), keep no uplift for ELS;
   b) demo ag 0.10 g instead of 0.15 g (moderate zone);
   c) check that the behaviour factor and the convective/impulsive combination are applied as spec_M3 says.
   Show a table: option -> raft diameter -> governing check.
Stop and wait for my choice before changing anything.
```
**What you do:** read the table Claude gives. My recommendation: choose **(a) + (b)**. Then answer:
```
Apply options a and b. Run pytest, validate and the demo. Target: all checks green, raft diameter realistic (report it). Update PROGRESS.md and DEMO results. Commit "realistic demo".
```
⚠️ Write down in a notebook: "uplift under earthquake + ag 0.10 = DEMO choices to confirm with the engineer".

---

## Step 3: Studio (the visual prototype with animations)
The full design is in `docs/spec_studio.md`. Your project already has `pipeline.run_study`, `ui_data.py` and all output files, so the Studio reuses them.

### Studio 1: API 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/spec_studio.md (sections 1, 2, 8).
Install fastapi and uvicorn (add to pyproject). Reuse pipeline.run_study and ui_data.py; do not duplicate engineering logic.
Create src/hydra_etudes/serialize.py (StudyResult -> JSON contract of spec_studio §2; modules without data -> status "not_implemented", never fake numbers) and src/hydra_etudes/api.py (POST /api/study, GET /api/study/demo, GET /api/validation, GET /api/files/{name} serving the files already written in outputs/<slug>/, static files from studio/).
Make sure M1b exports node x,y and 24 h series per node/link, and M4 exports N,V,M per section per combination (add if missing).
CLI: `python -m hydra_etudes studio` (starts uvicorn, opens the browser). Temporary studio/index.html showing the raw demo JSON.
tests/test_api.py: contract keys present, demo < 10 s. Commit. Update PROGRESS.md.
```

### Studio 2: shell, pipeline animation, 3D tower, checks, inspector 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/spec_studio.md (sections 3, 4, 5.0, 5.1, 5.9, 7, 8).
Build the Studio shell in studio/ (plain HTML/CSS/JS ES modules; CDN libs pinned: Plotly.js, Three.js, KaTeX; no npm, no build): design tokens, layout (pipeline stepper, top bar with PROTOTYPE watermark, main view, inspector drawer), hash router, views Projet (form + pipeline run animation with real run_time_ms), Vue d'ensemble (Three.js tower with water rising, KPI cards, 5 most critical checks), Vérifications (all checks, sort/filter). Any number with data-step-id opens the inspector (KaTeX formula, substituted, value, reference, check, clickable inputs). Respect prefers-reduced-motion. Check at 1440x900. Commit. Update PROGRESS.md.
```

### Studio 3: Hydraulique + EPANET animations 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/spec_studio.md (sections 5.2, 5.3, 7).
Implement studio/js/views/hydraulics.js and epanet.js (+ js/viz/network.js) exactly as spec: 24 h hourly balance animation with tank filling in sync, levels diagram, pipes table; EPANET network map coloured by pressure/velocity, time slider + play/pause/speed, moving dashes for flow direction, tank gauge, click node/pipe -> 24 h curve, table at selected hour, .inp download. Values only from the API, numbers linked to the inspector. 60 fps (precompute frames). Commit. Update PROGRESS.md.
```

### Studio 4: Géométrie + Charges (vent, séisme Housner) 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/spec_studio.md (sections 5.4, 5.5, 7).
Implement geometry.js and loads.js (+ js/viz/housner.js) exactly as spec: SVG section with dimensions and hover sync with 3D; weights bar + centre of gravity empty<->full; wind profile arrows + resultant; Housner animation (impulsive mass + convective mass on springs at real Ti, Tc, sloshing surface, "amplifié ×N"); combinations table with governing combo. Commit. Update PROGRESS.md.
```

### Studio 5: Structure + Ferraillage + Fondation 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/spec_studio.md (sections 5.6, 5.7, 5.8, 7).
Implement structure.js (deformed shape with amplification slider, N/V/M diagrams with combo selector and envelope, periods analytical vs PyNite, cross-check badge), rc.js (wall bands coloured by T with bar labels, elements table, steel ratio, shaft annulus with bars) and foundation.js (raft plan/section, animated soil pressure diagram vs q_adm, exaggerated tilt with moment bars, FS gauges, iteration chart). Commit. Update PROGRESS.md.
```

### Studio 6: Livrables + Validation + Présentation 🅿
```
Read CLAUDE.md, docs/PROGRESS.md, docs/spec_studio.md (sections 5.10, 5.11, 6).
The deliverable files already exist (note_de_calcul.docx, quantities.xlsx, plan_chateau.dxf, rapport_epanet.xlsx, structure_results.xlsx, epanet .inp, trace.json). Implement deliverables.js with downloads + previews (note as HTML from trace, DXF rendered to SVG with ezdxf drawing add-on, first sheet of each xlsx as HTML table), validation.js (summary per reference + coloured items), presentation.js (3-minute auto-play story through all views, French captions, arrow keys). Polish pass: spacing, colours, loading/error states, no console errors. Commit "studio v1". Update PROGRESS.md.
```

---

## Step 4: AI layer (text → project) 🅿
```
Read CLAUDE.md and docs/PROGRESS.md.
Implement src/hydra_etudes/ai_layer.py with the anthropic SDK: parse_request(text) -> ProjectInput via tool use with the ProjectInput JSON schema. Missing values -> demo defaults, returned as "hypothèses retenues" for user confirmation. The AI never produces result numbers. Add to the Studio Projet view (and Streamlit app) a text box "Décrivez votre projet" + confirmation before running. Key from env ANTHROPIC_API_KEY. Tests with mocked client. Commit.
```
You need an API key from console.anthropic.com (a few dollars of credit is enough). In PowerShell before starting the Studio: `$env:ANTHROPIC_API_KEY="your-key"`. Never put the key in a file you commit.

## Step 5: final review 🅿
Use **Prompt 11** from `hydra-demo-prompts-v2` (the version in your Hydra project), adding: "also review the Studio".

---

## How to check after each step
```
pytest
python -m hydra_etudes validate
python -m hydra_etudes demo
python -m hydra_etudes studio      (after Studio 1)
```
Then push to GitHub (`git push`) and tell me. I'll read the repo again and tell you what's next.
