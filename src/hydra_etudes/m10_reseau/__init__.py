"""M10 — Pipe study (adduction / distribution) from a longitudinal profile (spec_M10).

PROTOTYPE, not for construction. Modules: `profile` (CSV loader and geometry), `pdf_import`
(PDF drawings -> profile CSV), `pipes` (PE100 catalogue), `pv_reception` (checks of a supplier
acceptance report).
Every `run` returns (result, list[CalcStep]); titles are in French.
"""
