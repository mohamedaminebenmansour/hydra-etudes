# PROGRESS

## Done
- T0 Scaffold: src layout, pyproject (pytest, ruff), CLAUDE.md, git.
- T1 Core: trace.py, models.py (ProjectInput, StudyResult), config.py (cached
  YAML loader), config/{materials,demo_assumptions,checks}.yaml (all DEMO).
- T2 (Prompt 1b) trace v2 + BAEL91 materials: CalcStep(id, section, title,
  formula, substituted, inputs, value, unit, reference, check: Check, note);
  `step()` / `check()` helpers; codes/bael91.py.
- T2b align 1b with spec_00 + spec_M5 §1: FP formula fixed, display format,
  M5.MAT.* ids, note section numbers, `bael91.materials()` ->
  (BaelMaterials, steps), g weights/seismic keys. ref_01 A+B pass at 0.5 %. 53 tests.

## Decisions
- Ids `<module>.<GROUP>.<item>` (spec_00: M3.HOOP.B1); module = prefix.
  Materials: `M5.MAT.<ref_01 key>`, accidental suffix `_acc`.
- `section` = note section number. Materials default "4" (Hypotheses, spec_00 §4),
  overridable via `section=` until spec_outputs fixes numbering.
- Modules return `(results_model, list[CalcStep])` (spec_00 §3).
- Check(criterion, lhs, rhs, unit, ok, margin_pct); margin vs rhs in %.
  v1 `check=True/False` and `make_step` still accepted.
- substituted: floats 3 sig. figs round-half-up ("3.00"), ints as-is ("10"),
  `*`→`×`, `<=`→`≤`, `>=`→`≥`. Formula text stays ASCII (Greek = output modules).
- BAEL FP = min(2/3 fe, 110√(η ft28)) per spec_M5 §1 (NOT rev. 99 with 0.5 fe
  floor); FTP = min(0.5 fe, 90√(η ft28)); FTP for water-retaining elements.
- Coefficients named in formulas (`ft28 = a + b * fc28`), values from config.
- Gravity: g_weights 10.0 (1 t = 10 kN), g_seismic 9.81 (demo_assumptions.yaml).
- Spec pack lives in ~/Downloads/hydra-pack-v2 (docs/, prompts/, tests/reference/),
  NOT yet copied into the repo.
- Dev env: local `.venv` (Python 3.12) with pytest, ruff, pydantic, pyyaml.

## Next
- Copy spec pack into repo (docs/spec_*.md, tests/reference/, prompts/).
- spec_M5 §1 leftovers for M5: τu limit, covers (≥3 cm water, 5 cm foundations).
- Prompt V: validation.py + registry; ref_01 adapter = bael91.materials().
- Then Prompt 2: M1 hydraulics.
