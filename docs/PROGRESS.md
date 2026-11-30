# PROGRESS

## Done
- T0 Scaffold. T1 Core: trace, models, cached config loader, DEMO yaml.
- T2 (1b) trace v2 + BAEL91 materials; T2b aligned with spec_00 + spec_M5 §1
  (FP formula fix, M5.MAT.* ids, × ≤ ≥ display, `bael91.materials()`).
- T3 (Prompt V) validator: `validation.py`, `validation_registry.py`,
  `python -m hydra_etudes validate` -> outputs/validation/{VALIDATION_REPORT.md,
  VALIDATION_REPORT.html, validation.json}. ref_01 100 % green (19/19),
  ref_02 materials 8/8 green, rest NOT IMPLEMENTED. 62 tests pass.

## Decisions
- Ids `<module>.<GROUP>.<item>`; section = note number (materials "4").
- Modules return `(results_model, list[CalcStep])`.
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`.
- BAEL FP = min(2/3 fe, 110√(η ft28)) (spec_M5 §1, not rev. 99).
- Gravity: g_weights 10.0, g_seismic 9.81.
- tests/reference copied byte-identical from ~/Downloads/hydra-pack-v2
  (`.gitattributes -text`); never edit it. Other specs still only in the pack.
- Reference layouts: A top `module`+`cases`, B top `module`+`inputs`+`expected`,
  C named blocks `{module, inputs, expected}`; other dicts = context only.
  Missing status = exact; missing tol = 0 (strict equality).
- GREEN/RED for exact+approx (tol inclusive, or computed <= max); inconsistent
  ORANGE; info shown; GREY = no adapter / NotImplementedError / key missing.
  Adapter exception = RED with error in note (never silent).
- Only exact RED fails (CLI exit 1, tests/test_references.py).
- % green = green / (exact+approx items, grey included) = real progress.
- Adapters reject unknown input keys; missing inputs fall back to config.
- outputs/ is gitignored. Package installed editable in .venv (--no-deps).

## Next
- Prompt 2: M1 hydraulics + adapter `m1_hydraulics` (ref_02 hydraulics).
- spec_M5 §1 leftovers for M5: τu limit, covers.
- Copy remaining specs into docs/ when needed by each prompt.
