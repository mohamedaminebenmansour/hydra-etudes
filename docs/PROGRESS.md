# PROGRESS
## Status (2026-12-04): modules 1-9 + pipeline + Streamlit app + Studio v1 + AI text box + final review; M10 (réseau) step R1, pytest 472 passed
## Done (validator PASS ref_01-04, ref_06, AUDIT.md: no H/M open)
- T0-T10: M1-M9, M1b, design_loop, pipeline, `validate`, `streamlit run src/hydra_etudes/app.py`, ui_data.py.
- T11 demo (docs/DEMO_DECISIONS.md, `python -m hydra_etudes demo`): 1147 steps, 119 checks, 0 fail, raft 8.45 m, need 92.2 m3.
- Studio 1-5: `python -m hydra_etudes studio` (api.py, serialize.py = JSON contract); one view per module. Shared: parts.js, player.js, charts.js (Plotly), diagrams.js (SVG). Added for the drawings, used by no check: M4.DEF (PyNite shape, before P-Delta), M6 M_stab, As_prov of slabs/raft, M8.RATIO (note 11.7), LOOP `raft` (diameters tried).
- Studio 6: Livrables (previews.py, `/api/preview/{name}`), Validation (`/api/validation/report`), Présentation (13 scenes, 180 s, arrows / space / Esc). Red states seen on screen with two failing projects, drawings fixed.
- Text box (`/api/describe`, both apps): providers in config/ai.yaml `provider`: rules (DEFAULT, text_rules.py, no AI, no network), gemini, ollama, anthropic (ai_layer.py). Gemini run for real on 2026-12-04; Ollama and Claude with mocks only.
- Final review: docs/REVIEW.md (16 fixes, tests/test_review.py; open points E1-E14 engineer, O1-O7 owner).
- M10 R1 (spec_M10 §1-2): package m10_reseau: profile.py (CSV loader, geometry, depth consistency), pipes.py (PE100 SDR11/17), pv_reception.py; config pipes.yaml, network_criteria.yaml. Validator: ref_06 100 %, ref_05 profile_geometry 8/8 (12 grey: hydraulics, water hammer).
## Decisions
- M10 private data (data/real, ref_05, ref_06: gitignored): read at run time only. Reference with a missing `data_file` = SKIPPED (Summary.skipped, no item); tests skip. `data_file` reaches every adapter of the file as inputs["data_file"].
- M10 configs are in NETWORK_CONFIG_NAMES, not CONFIG_NAMES (else their DEMO values appear in the tank study). Titles in French.
- M10 PV: a missing measurement = None, never a pass. Test pressure with the mean wall (ref_06) and the minimum wall (ISO 1167-1), both traced.
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`; cm² display 2 dec.
- M2: z = 0 at ground. M3: masses t (1 t = 10 kN). M4: delta <= H/500; PyNite vs M3 5 %.
- M5: FTP water elements, FP roof/raft; sigma_b <= 1.1 ft28 (TO CONFIRM); wall base M, V0 from DEMO shell tables; slab + raft = RingPlate (FD check 0.1 %).
- M6: ELS/ELU sigma 3/4 <= q_adm, e <= Dr/8, s_min >= 0; ACC partial uplift, N/A' (EC7), e <= Dr/4.
- Demo: P0 900, fire 30 m3, ag 0.10 g. Former values pinned in tests/conftest.py.
- Loop: failing check prefix -> dimension (+step); raft fed back to M2; final run full PyNite. Server: api.CloseAfterClient (WinError 10054).
- Outputs: writers read only StudyResult + config/outputs.yaml. Excel: values + formulas. DXF: units m, schematic rebar. App: texts in config/ui_fr.yaml. Cost = DEMO prices (costs.yaml, TND), M8.COST.*.
- Studio JSON: engine units (meta.units), EPANET flow L/s, 24 values (t = 24 h dropped), keys `ELU2_FULL`; extra keys: design_loop, cost, files (?slug=), note. Errors: {detail: [French]} 422 / 501 (columns) / 500.
- Studio trace: `links` {symbol: source step | project:<field>} found from full-precision values (trace_links.py; no certain origin = no link), `title_fr` for checks only. Run = one POST, then replay (measured times).
- Plotly draws once; frames only move a cursor, clip, dashes. Hourly EPANET values have no CalcStep: only extremes open.
- M3 adds WIND.z_R and SEIS.d_i, d_c (d = q Sd (T/2pi)^2, EC8-1 4.3.4): drawings only. Housner: wave ×1, no damping.
- Previews: openpyxl stores no formula results, so previews.py computes the few functions our writers use (unknown formula = shown as text). Note preview = `note` of the JSON (m9 group_steps), without the Word tables and figures.
- Presentation drives the real views (their play buttons, combo list): a new scene = one entry in SCENES.
- AI: parse_request returns (project, assumptions, warnings, provider, notice); failure, no key or invalid values -> rules + notice. Keys: environment only, never logged. Seismic words -> DEMO ag table (ai.yaml) for every provider. Range or two values = left out + warning. Only the tool input is used, never the model's sentences. Missing = demo default, levels too (warning if only one is given). Strict tool without bounds: ProjectInput checks them.
- Bars that do not fit = failed check `*.check_bars`, added after the loop (does not drive sizing). Input limits: checks.yaml. Streamlit fields: start values given as widget defaults (`form_start`), not only in session_state (lost by an early click).
## Next
- M10 R2: hydraulics (§3), slope blocks and cover (§4), then R3-R4; R4 empties PENDING_REFS. M10 is not in the pipeline or CLI yet.
- M10 to confirm: "projet" = axis or invert, PE wall/OD tables against a supplier catalogue, duration of the hydrostatic test.
- REVIEW.md E1-E3 first: tank level in EPANET, raft steel under ACC, seismic water pressure on the wall.
- Gemini free tier is often overloaded (503, timeouts up to 60 s): shorter timeout? Ollama and Claude: first real run.
- To confirm: prices (costs.yaml), wall base tables, watertightness 1.1 ft28, DEMO_DECISIONS.md §4, §6.
- Demo network: 25 of 26 pipes < 0.5 m/s at peak (DN 90 minimum): shown « lente », no check.
- French titles for non-check steps, French note and Excel files; traced steps for total steel/concrete.
- To review: bottom slab 265 kg/m3 (0.25 m thick); no hoop steel in the freeboard; owner, location in ProjectInput?
