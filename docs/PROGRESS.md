# PROGRESS

## Status (2026-12-03): modules 1-9 + pipeline + Streamlit app + Studio API, pytest 261 passed
- Validator PASS (ref_01-04), AUDIT.md: no H/M open.

## Done
- T0-T8: scaffold, trace, config, bael91, validator (`validate`), M1-M6, M1b, design_loop.
- T9 outputs (spec_outputs): pipeline.run_study -> StudyResult + outputs/<slug>/ files (M7-M9).
- T10 app: `streamlit run src/hydra_etudes/app.py` (French), ui_data.py (view models), cost M8.
- T11 realistic demo (docs/DEMO_DECISIONS.md) + `python -m hydra_etudes demo`: 1099 steps,
  106 checks, 0 fail, 4.4 s, raft 8.45 m (was 14.20), needed volume 92.2 m3.
- Studio 1: `python -m hydra_etudes studio` (api.py FastAPI, serialize.py = JSON contract,
  studio/index.html temporary raw JSON); M1b exports network x,y + hourly series, M3 wind profile.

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
- App: app.py renders only; labels, demo inputs, translations in config/ui_fr.yaml.
- Cost = concrete + steel x DEMO prices (costs.yaml, TND), traced M8.COST.*, note 11.6.
- Studio JSON: engine units (meta.units), EPANET flow L/s, 24 values (t = 24 h dropped), keys
  `ELU2_FULL`; extra keys vs spec §2: design_loop, cost, files (urls with ?slug=), watermark.
  Errors: {detail: [French]} 422 / 501 (columns) / 500. demo_assumptions = YAML comments "DEMO".

## Next
- To confirm: prices in costs.yaml (350 TND/m3, 4.5 TND/kg are placeholders),
  wall base tables, watertightness 1.1 ft28, demo choices (DEMO_DECISIONS.md §4, §6).
- Raft steel uses ELU/ELS only: add ACC design (seismic needs 14-23 cm2/m, 15.4 provided).
- Studio 2, shell + 3D (NEXT_STEPS.md step 3); ai_layer (text -> ProjectInput); cover fields (owner, location) in ProjectInput?
