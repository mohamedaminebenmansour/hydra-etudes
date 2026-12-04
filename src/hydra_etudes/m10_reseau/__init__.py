"""M10 — Pipe study (adduction / distribution) from a longitudinal profile (spec_M10).

PROTOTYPE, not for construction. Modules: `profile` (CSV loader and geometry), `pdf_import`
(PDF drawings -> profile CSV), `pipes` (PE100 catalogue), `pv_reception` (checks of a supplier
acceptance report), `scenarios` (DE, PN, H0, Q and their origin; run of one profile file),
`hydraulics` (steady state, checks, PN / BC options), `epanet` (WNTR model and cross-check),
`slope_blocks` (RAMPE / PENTE blocks, minimum slopes, cover), `equipment` (ventouses, vidanges),
`water_hammer` (celerity, surge, verdict per PN), `quantities` (trench, pipe, DEMO cost).
Files: `outputs` (entry point, all the files of one profile), `bundle` (what the writers read),
`drawing` (DXF), `workbook` (Excel), `note` (docx and figure).
Every `run` returns (result, list[CalcStep]); titles are in French.
"""
