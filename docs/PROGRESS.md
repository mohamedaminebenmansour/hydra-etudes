# PROGRESS
## Status (2026-12-04): modules 1-9 + pipeline + Streamlit app + Studio v1 + AI text box, pytest 334 passed
## Done (validator PASS ref_01-04, AUDIT.md: no H/M open)
- T0-T10: M1-M9, M1b, design_loop, pipeline, `validate`, `streamlit run src/hydra_etudes/app.py`, ui_data.py.
- T11 demo (docs/DEMO_DECISIONS.md, `python -m hydra_etudes demo`): 1134 steps, 106 checks, 0 fail, raft 8.45 m, need 92.2 m3.
- Studio 1-5: `python -m hydra_etudes studio` (api.py, serialize.py = JSON contract); one view per module. Shared: parts.js,
  player.js, charts.js (Plotly), diagrams.js (SVG). Added for the drawings, used by no check: M4.DEF (PyNite shape, before
  P-Delta), M6 M_stab, As_prov of slabs/raft, M8.RATIO (note 11.7), LOOP `raft` (diameters tried).
- Studio 6: Livrables (previews.py, `/api/preview/{name}`), Validation (`/api/validation/report`), Présentation
  (13 scenes, 180 s, arrows / space / Esc). Red states seen on screen with two failing projects, drawings fixed.
- AI layer (ai_layer.py, config/ai.yaml, `/api/describe`): text -> inputs to confirm, in both apps. NEVER RUN AGAINST THE REAL CLAUDE API (no key here): tests and browser checks use the SDK on a fake transport.
## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`; cm² display 2 dec.
- M2: z = 0 at ground. M3: masses t (1 t = 10 kN). M4: delta <= H/500; PyNite vs M3 5 %.
- M5: FTP water elements, FP roof/raft; sigma_b <= 1.1 ft28 (TO CONFIRM); wall base M, V0 from DEMO shell tables; slab + raft = RingPlate (FD check 0.1 %).
- M6: ELS/ELU sigma 3/4 <= q_adm, e <= Dr/8, s_min >= 0; ACC partial uplift, N/A' (EC7), e <= Dr/4.
- Demo: P0 900, fire 30 m3, ag 0.10 g. Former values pinned in tests/conftest.py.
- Loop: failing check prefix -> dimension (+step); raft fed back to M2; final run full PyNite. Server: api.CloseAfterClient (WinError 10054).
- Outputs: writers read only StudyResult + config/outputs.yaml. Excel: values + formulas. DXF: units m, schematic rebar. App: texts in config/ui_fr.yaml. Cost = DEMO prices (costs.yaml, TND), M8.COST.*.
- Studio JSON: engine units (meta.units), EPANET flow L/s, 24 values (t = 24 h dropped), keys `ELU2_FULL`;
  extra keys: design_loop, cost, files (?slug=), note. Errors: {detail: [French]} 422 / 501 (columns) / 500.
- Studio trace: `links` {symbol: source step | project:<field>} found from full-precision values (trace_links.py; no certain origin = no link), `title_fr` for checks only. Run = one POST, then replay (measured times).
- Plotly draws once; frames only move a cursor, clip, dashes. Hourly EPANET values have no CalcStep: only extremes open.
- M3 adds WIND.z_R and SEIS.d_i, d_c (d = q Sd (T/2pi)^2, EC8-1 4.3.4): drawings only. Housner: wave ×1, no damping.
- Previews: openpyxl stores no formula results, so previews.py computes the few functions our writers use (unknown
  formula = shown as text). Note preview = `note` of the JSON (m9 group_steps), without the Word tables and figures.
- Presentation drives the real views (their play buttons, combo list): a new scene = one entry in SCENES.
- AI: parse_request returns (project, assumptions, warnings). Only the tool input is used, never the model's sentences. Missing = demo default, levels too (warning if only one is given). Strict tool without bounds: ProjectInput checks them.
## Next
- First real run of the AI layer with a key: is the request accepted, are the values right (units, missing fields)?
- Bars that do not fit (`bars.fits` false) make an element "not OK" without a CalcStep: not counted in the checks total.
  `checks_ok` of the raft/slab rows ignores the shared shear check (Word, Excel); the Studio shows both.
- To confirm: prices (costs.yaml), wall base tables, watertightness 1.1 ft28, DEMO_DECISIONS.md §4, §6.
- Raft steel uses ELU/ELS only: add ACC design (seismic needs 14-23 cm2/m, 15.4 provided).
- Demo network: 25 of 26 pipes < 0.5 m/s at peak (DN 90 minimum): shown « lente », no check.
  M1b puts the tank at Cr, not at the given tower height: a tower too low still passes EPANET (only M1 fails).
- French titles for non-check steps, French note and Excel files; traced steps for total steel/concrete.
- To review: bottom slab 265 kg/m3 (0.25 m thick); no hoop steel in the freeboard; owner, location in ProjectInput?
