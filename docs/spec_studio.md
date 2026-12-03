# spec_studio: Hydra Studio, the visual prototype of the whole study

Goal: one web app that shows **everything the engine does**, module by module, with simulations and animations, so the owner understands in 3 minutes and an engineer can inspect every number.
All data comes from the **real engine** (run_study). No fake numbers. If a module is not implemented, its view shows a grey "Module en cours" state.

---

## 1. Tech stack (simple for a beginner, fast, no build step)
- **Backend:** FastAPI (`src/hydra_etudes/api.py`), uvicorn. Serves the API and the static frontend.
- **Frontend:** plain HTML + CSS + JavaScript ES modules in `studio/` (no React, no npm, no build).
  Libraries from CDN (pinned versions): **Plotly.js** (charts, animated frames), **Three.js** (3D tower), **KaTeX** (formulas rendered like a real note).
- Start: `python -m hydra_etudes studio` → opens `http://127.0.0.1:8000`.
- Performance: one `POST /api/study` returns the full study JSON (< 10 s); all animations run client-side from that JSON (no server calls during animation). Target 60 fps; use `requestAnimationFrame`; Plotly `animate` for time series.

## 2. Data contract (`GET/POST` JSON)
`POST /api/study` body = ProjectInput → returns:
```
{ "meta": {project, run_time_s, engine_version, code_system, demo_assumptions: [...]},
  "modules": [ {id:"M1", name:"Hydraulique", status:"ok|warning|error|not_implemented", run_time_ms, checks_ok, checks_ko} ... ],
  "trace": [CalcStep ...],
  "hydraulics": {...hourly table, levels, pipes...},
  "epanet": {nodes:[{id,x,y,elev}], links:[{id,from,to,dn,length}], times:[0..23],
             pressure:{node_id:[24]}, velocity:{link_id:[24]}, flow:{link_id:[24]}, tank_level:[24]},
  "geometry": {elements:[{name, type, dims, volume, z0, z1}]},
  "loads": {table, wind_profile:[{z, q, t}], housner:{mi,mc,hi,hc,Ti,Tc,Vi,Vc}, combinations:[...]},
  "structure": {sections:[{z, N:{combo:val}, V:{...}, M:{...}}], top_displacement, periods},
  "rc": {elements:[{name, As_req, As_min, bars, As_prov, checks}] , wall_bands:[{band, h, T, As_req, bars}]},
  "foundation": {cases:[{combo, N, M, e, smax, smin, s34, FS_overturning, FS_sliding, ok}], raft, iterations:[...]},
  "validation": {summary, items}   // from validation.json if present
}
```
Add `GET /api/study/demo` (demo case), `GET /api/validation`, `GET /api/files/{name}` (docx/xlsx/dxf/inp when they exist).

## 3. UX principles
- **Story first, detail on demand:** every screen opens with 3–4 big numbers + a verdict, then the visual, then "Voir le calcul" which opens the exact CalcSteps.
- **Every number is clickable** → side panel "D'où vient ce chiffre ?": formula (KaTeX), substituted values, result, reference, check, and links to the inputs (which are clickable too). This traceability is the product's signature.
- **Colour language:** green = OK, red = NOT OK, orange = warning/inconsistent, grey = not implemented, blue = water, concrete grey, steel red-brown. Same everywhere.
- **French UI**, technical units as in real notes (t, kN, MPa, cm², m³, bar).
- **Watermark** in the header: "PROTOTYPE – NE PAS UTILISER POUR EXÉCUTION".
- Light theme, sober, engineering-office look: neutral background, one accent colour, Inter/system font, monospace for numbers; 8 px spacing grid; cards with subtle borders; no gradients/emoji.
- Accessible: contrast AA, focus visible, keyboard nav, `prefers-reduced-motion` disables animations.
- Desktop first (1440×900), still usable at 1280.

## 4. Layout
- **Left sidebar** = the study pipeline as a vertical stepper: Projet → Hydraulique → EPANET → Géométrie → Charges → Structure → Ferraillage → Fondation → Vérifications → Livrables → Validation. Each step shows a status dot and checks count.
- **Top bar:** project name, "Lancer l'étude" button, run time, code system badge (BAEL 91 · NV65 · Housner), Demo/Presentation mode toggle.
- **Main area:** the selected view. **Right drawer:** calculation inspector (CalcStep detail).

## 5. Screens (one per module, "each app")

### 5.0 Projet (input)
Form (ProjectInput) with demo defaults + text box "Décrivez votre projet" (AI later). On run: **pipeline animation**: each module card lights up in sequence (pending → running spinner → ok/warn/ko) with its real run_time_ms; then auto-navigate to Overview.

### 5.1 Vue d'ensemble
- Big **3D tower** (Three.js), rotatable: raft, shaft, tank, water inside (transparent blue), dimension labels. Water level animated to "full".
- KPI cards: capacity, radier level, min pressure in network, FS overturning, steel total (kg), concrete (m³), checks ✔/✘.
- "Tableau des vérifications" mini-list of the 5 most critical checks (lowest margin first).

### 5.2 Hydraulique (replaces the Excel sheet of the hydraulic engineer)
- Population projection line chart (P0 → Pn).
- **Hourly balance animation (24 h):** play button; bars of consumption vs supply per hour, cumulative curve drawing itself, a tank drawing filling/emptying in sync; final annotation ΔV+max, ΔV−max → V_reg + fire reserve = V_total vs adopted volume.
- Levels diagram: vertical section showing TN, radier, overflow, fire reserve level, critical user level and required pressure (animated arrows).
- Pipes table (role, Q, DN, V, ΔH) with velocity bars coloured by limits.

### 5.3 EPANET (replaces the EPANET GUI)
- **Network map** (Plotly scatter/lines with node x,y): nodes coloured by pressure, pipes coloured by velocity, line width by flow, tank and source icons.
- **Time slider 0–23 h + play/pause + speed (1×, 4×)**: colours update each hour, flow direction shown by moving dash animation on pipes; tank gauge on the side shows level.
- Click node → pressure 24 h curve; click pipe → velocity/flow 24 h curve.
- Legend with min/max limits; table toggle (nodes/links at selected hour) like the EPANET report.
- Badge "Moteur EPANET 2.2 via WNTR" and download .inp.

### 5.4 Géométrie
- 2D vertical section (SVG) with all dimensions (cotations), element list with volume and weight; hover highlights the element in the section and in the 3D view.

### 5.5 Charges (descente des charges, vent, séisme)
- Stacked bar "poids par élément" + totals vide/plein + centre of gravity marker moving between empty and full.
- **Wind:** profile along height (arrows growing with z, NV65 factor), resulting force arrow at its application point; toggle vide/plein.
- **Seismic Housner animation:** tank section with two masses (impulsive mi fixed to the wall, convective mc on springs) oscillating at their real periods Ti and Tc (scaled amplitude), plus a sloshing water surface wave; display mi, mc, hi, hc, Ti, Tc, Vi, Vc, V and sloshing height vs freeboard.
- Combinations table with the governing combo highlighted.

### 5.6 Structure (replaces Robot's results view)
- **3D/2D deformed shape** of the shaft under the selected combination, amplification slider (×1 to ×500), animated from 0 to full load.
- N, V, M diagrams along height (like Robot), combo selector, envelope toggle.
- Periods (analytical vs PyNite modal), top displacement vs limit H/500, PyNite cross-check badge (difference %).

### 5.7 Ferraillage
- Wall: section with **bands** coloured by hoop tension, bars drawn per band (label "2×5 HA12/ml"), click band → CalcSteps T → As_req → bars.
- Elements table (As_req, As_min, bars, As_prov, ELU/ELS ✔/✘), steel ratio kg/m³ per element.
- Shaft section (annulus) with bars around + interaction check gauge.

### 5.8 Fondation
- Raft plan + section; **soil pressure diagram** under the raft (trapezoid, σmax/σmin/σ3/4 vs q_adm line), combo selector, animated transition between combos.
- Overturning visual: tower tilting slightly (exaggerated) with stabilising vs overturning moment bars; FS gauges for overturning and sliding.
- Iteration history: raft diameter per iteration (small chart).

### 5.9 Vérifications
- Single table of ALL checks: module, criterion, value, limit, margin %, ✔/✘, filter and sort by margin. Click → inspector.

### 5.10 Livrables (after Prompt 7)
- Cards for Note de calcul (docx), Métré & devis (xlsx), Plans (dxf), Réseau (inp), Trace (json) with download and preview:
  - note preview = HTML rendering of the same chapters (from trace),
  - DXF preview = SVG produced server-side with ezdxf's drawing add-on,
  - xlsx preview = first sheet as HTML table.
- Before Prompt 7: cards in grey "disponible après l'étape Livrables".

### 5.11 Validation
- Embed validation summary: per reference % green, items table with colours (green/red/orange/grey), link to full HTML report.

## 6. Presentation mode (for the owner)
Toggle "Présentation": full screen, auto-plays a 3-minute story: input typed → pipeline lights up → 3D tower → hydraulic 24 h animation → EPANET network animation → Housner sloshing → deformed shape → reinforcement → foundation → checks all green → deliverables. Next/previous with arrow keys, captions in French at the bottom. Each step uses the real study data.

## 7. Animation rules
- Durations 200–400 ms for UI transitions; simulations at real-time ratio shown (e.g. "24 h en 12 s").
- Easing: ease-out for entries, linear for time simulations.
- Never animate numbers that are not from the study; amplitudes may be scaled but must say "amplifié ×N".
- `prefers-reduced-motion`: show final states, no motion.

## 8. Folder structure
```
studio/
  index.html
  css/tokens.css  css/app.css
  js/app.js (router, state)  js/api.js  js/inspector.js
  js/views/overview.js hydraulics.js epanet.js geometry.js loads.js structure.js rc.js foundation.js checks.js deliverables.js validation.js presentation.js
  js/viz/tower3d.js  network.js  housner.js  diagrams.js  formulas.js
src/hydra_etudes/api.py  src/hydra_etudes/serialize.py (StudyResult -> JSON contract)
tests/test_api.py (contract keys present, demo study < 10 s)
```
