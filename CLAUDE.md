# hydra-etudes

## Purpose
Deterministic engine producing a full study of an elevated reinforced-concrete
water tank (château d'eau) + an EPANET demo. Prototype, NOT for construction.

## Units
- SI only: m, kN, kPa, MPa, kg, s.
- Convert to other units only for display.

## Calculation traceability
- Every calculation function is pure.
- Every calculation records a `CalcStep(id, title, formula, inputs, value, unit, reference, check)`
  via `src/hydra_etudes/trace.py`.

## Coefficients and assumptions
- All coefficients and assumptions come from `config/*.yaml`.
- Never hardcode a standard coefficient in code.

## No LLM in the engine
- The engine never uses an LLM.
- `ai_layer.py` only converts text to `ProjectInput`.

## Tests
- Each module has tests in `tests/` with hand-calculated expected values (tolerance 1%).

## Workflow
- Before coding a module, read ONLY `docs/spec_<module>.md` and `docs/PROGRESS.md`.
- After each task:
  1. Run `pytest`.
  2. Update `docs/PROGRESS.md` (done, decisions, next); keep it under 40 lines.

## Allowed libraries
numpy, pydantic v2, pyyaml, wntr, PyniteFEA, ezdxf, openpyxl, python-docx,
matplotlib, streamlit, anthropic, scipy, pypdfium2, pytesseract, Pillow (V9 pack, owner-approved),
pyshp, pyproj (in use since V8), ifcopenshell (IFC export, owner-approved 2026-12-10),
tsnet (water-hammer transient on top of wntr, MIT, owner-approved 2026-12-11),
geofound, tifffile, imagecodecs (free tools, docs/spec_outils.md; asked by the owner 2026-12-25,
confirmed by merging that PR).
