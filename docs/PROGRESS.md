# PROGRESS
## Status (2026-12-03): modules 1-9 + pipeline + Streamlit app + Studio shell, pytest 270 passed
- Validator PASS (ref_01-04), AUDIT.md: no H/M open.
## Done
- T0-T9: scaffold, trace, config, bael91, `validate`, M1-M6, M1b, design_loop, pipeline + outputs (M7-M9).
- T10 app: `streamlit run src/hydra_etudes/app.py` (French), ui_data.py (view models), cost M8.
- T11 realistic demo (docs/DEMO_DECISIONS.md) + `python -m hydra_etudes demo`: 1099 steps,
  106 checks, 0 fail, 4.4 s, raft 8.45 m (was 14.20), needed volume 92.2 m3.
- Studio 1: `python -m hydra_etudes studio` (api.py FastAPI, serialize.py = JSON contract).
- Studio 2: studio/ shell (stepper, hash router, inspector), views Projet, Vue d'ensemble (tower3d),
  Vérifications; other steps = views/module.js (grey state + checks). GET /api/form.
## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`; cm² display 2 dec.
- M2: z = 0 at ground. M3: masses t (1 t = 10 kN). M4: delta <= H/500; PyNite vs M3 5 %.
- M5: FTP water elements, FP roof/raft; sigma_b <= 1.1 ft28 (TO CONFIRM); wall base M, V0
  from DEMO shell tables; slab + raft = RingPlate (FD check 0.1 %).
- M6: ELS/ELU sigma 3/4 <= q_adm, e <= Dr/8, s_min >= 0; ACC partial uplift, N/A' (EC7), e <= Dr/4.
- Demo: P0 900, fire 30 m3, ag 0.10 g. Former values pinned for old tests in tests/conftest.py.
- Loop: failing check prefix -> dimension (+step); raft fed back to M2; final run full PyNite.
- Outputs: writers read only StudyResult + config/outputs.yaml (labels, layers, file names).
  Pipeline adds bael91.materials() steps (note ch. 4) and results["hypotheses"].
- Note: chapters spec_00 §4; step -> chapter = first number of section; sub-headings from
  outputs.yaml. Watermark = VML in header; TOC field (updated by Word on opening).
- Excel: values + formulas (fullCalcOnLoad). DXF: units m, dimlfac = 1, schematic rebar.
- App: app.py renders only; texts in config/ui_fr.yaml. Cost = DEMO prices (costs.yaml, TND), M8.COST.*.
- Studio JSON: engine units (meta.units), EPANET flow L/s, 24 values (t = 24 h dropped), keys
  `ELU2_FULL`; extra keys: design_loop, cost, files (urls with ?slug=), watermark.
  Errors: {detail: [French]} 422 / 501 (columns) / 500. demo_assumptions = YAML comments "DEMO".

- Studio trace: `links` {symbol: source step | project:<field>} found from full-precision values
  (trace_links.py; no certain origin = no link), `title_fr` for checks only. Run = one POST, then
  replay with measured times. New view: replace `moduleView` in ROUTES (app.js); charts: loadPlotly.
## Next
- To confirm: prices in costs.yaml (350 TND/m3, 4.5 TND/kg are placeholders),
  wall base tables, watertightness 1.1 ft28, demo choices (DEMO_DECISIONS.md §4, §6).
- Raft steel uses ELU/ELS only: add ACC design (seismic needs 14-23 cm2/m, 15.4 provided).
- Studio 3 (NEXT_STEPS.md); French titles for non-check steps; traced steps for total steel/concrete.
- ai_layer (text -> ProjectInput); cover fields (owner, location) in ProjectInput?
