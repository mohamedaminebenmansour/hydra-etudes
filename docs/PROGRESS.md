# PROGRESS

## Done
- T0 Scaffold: src layout, pyproject (pytest, ruff), CLAUDE.md, git.
- T1 Core: trace.py, models.py (ProjectInput, StudyResult), config.py (cached
  YAML loader), config/{materials,demo_assumptions,checks}.yaml (all DEMO).
- T2 trace v2 + BAEL91 materials: CalcStep(id, section, title, formula,
  substituted, inputs, value, unit, reference, check: Check, note);
  helpers `step()` (computes value + substituted string) and `check()`;
  codes/bael91.py: ft28, eij, evj, fbu, sigma_bc, fsu, sigma_s_fp/ftp,
  sigma_s (dispatch). 54 tests pass.

## Decisions
- Step ids `<module>.<name>`; module = prefix (Trace.by_module).
- Check(criterion, lhs, rhs, unit, ok, margin_pct); margin = reserve vs rhs in %
  (negative if failed). v1 `check=True/False` still accepted (-> Check(ok=...)).
- `inputs` kept on CalcStep (symbol values) for v1 compatibility + traceability.
- Substitution: whole-word symbols only, single regex pass, negatives in ().
  3 sig. figs, strict, round half up: 3.0->"3.00", 10->"10.0", 32164->"32200".
- Formulas use named coefficients (`ft28 = a + b * fc28`); numbers come from
  config/materials.yaml so substituted text shows the config values.
- materials.yaml: top-level code_system=BAEL91, cracking_water_elements=FTP,
  eta=1.6, gamma_b/gamma_s {durable, accidental}; `bael91:` block holds fc28=25,
  fe=400 (DEMO) + all BAEL coefficients. EC2 blocks kept, marked reference only.
- bael91 functions: optional args override config; `mat=` injects a config dict.
- docs/spec_00_general.md and spec_M5 do NOT exist yet: BAEL91 formulas taken
  from BAEL 91 rev.99 A.2.1 / A.4.3 / A.4.5 — re-check against spec_M5 §1.
- Dev env: local `.venv` (Python 3.12) with pytest, ruff, pydantic, pyyaml.

## Next
- Add docs/spec_00_general.md + spec_M5.md; reconcile bael91 with spec_M5 §1.
- Hydraulics module (demand, storage volume, pressure at critical user).
- Then: loads, wind, seismic, tank (M5/M6), support, foundation, EPANET (wntr),
  report export, ai_layer.
