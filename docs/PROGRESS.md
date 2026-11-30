# PROGRESS

## Done
- T0 Scaffold: src layout, pyproject (pytest, ruff), CLAUDE.md, git.
- T1 Core: `trace.py` (CalcStep, make_step, Trace), `models.py` (ProjectInput,
  StudyResult, ChecksSummary), `config.py` (cached YAML loader),
  `config/{materials,demo_assumptions,checks}.yaml` (all DEMO). 22 tests pass.

## Decisions
- CalcStep ids are `<module>.<name>`; module = prefix, used by Trace.by_module.
- CalcStep is frozen; `check`: True ok / False fail / None = not a check.
- Pure calc functions return CalcStep(s); the caller adds them to a Trace.
- Trace rejects duplicate ids (also on model_validate).
- StudyResult.checks is computed from the trace (never stored separately).
- Config keys carry the unit as suffix (`fck_mpa`, `cover_m`); every YAML has
  `meta.status: DEMO`. `load_config` returns deep copies of a cached parse.
- `get(name, "a.b.c")` raises KeyError on missing key (no silent defaults).
- Config dir = `<repo>/config`, override with env `HYDRA_CONFIG_DIR`.
- ProjectInput: frozen, extra=forbid; soil_class = EN 1998-1 A..E;
  critical user must be below tank floor (ground + tower height).
- Dev env: local `.venv` (Python 3.12) with pytest, ruff, pydantic, pyyaml only.

## Next
- Write docs/spec_hydraulics.md, then implement hydraulics module
  (demand, storage volume, pressure at critical user).
- Then specs + modules: loads, wind, seismic, tank structure, support,
  foundation, EPANET demo (wntr), report export, ai_layer.
