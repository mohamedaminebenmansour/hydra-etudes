# RUN LOG (PROTOTYPE – NOT FOR CONSTRUCTION)

Checks are run by the orchestrator with `.venv/Scripts/python.exe` after each step.
Baseline before the run: 235 tests passed, validation PASS, raft 14.20 m; no `demo` command existed.

## Step 2: realistic demo
- Status: GREEN (0 fix attempts)
- Tests: 239 passed | Validation: PASS, 0 exact RED (ref_01-04 100 % green; ref_02: 1 INCONS, 1 NOT-IMPL, as at baseline)
- Demo: 106 checks, 0 fail, 1099 steps | Raft: 8.45 m | Run time: 4.6 s
- Files: config/{foundation,hydraulics,ui_fr}.yaml, src/hydra_etudes/__main__.py, docs/{DEMO_DECISIONS,PROGRESS}.md,
  tests/{conftest,test_demo}.py (new), tests/test_{app,design_loop,m1_hydraulics,m6_foundation,outputs}.py
- Summary:
  1. Applied (a) ACC partial uplift, core_ratio 0.25 and (b) ag 0.10 g; population 900, fire reserve 30 m3; added the `demo` command.
  2. Five test files had the former demo inputs pinned; no expected value or assertion changed.
  3. OPEN for engineer: raft steel is designed from ELU/ELS only, not the earthquake case: 15.4 cm2/m provided at the bottom
     vs 14.4-23.0 by the sub-agent's side calculation. "0 fail" does not cover this (DEMO_DECISIONS.md section 6).

## Studio 1: API
- Status: GREEN (0 fix attempts)
- Tests: 261 passed | Validation: PASS, 0 exact RED (unchanged)
- Demo: 106 checks, 0 fail, 1099 steps | Raft: 8.45 m | Run time: 5.3 s
- Files: src/hydra_etudes/{api,serialize}.py (new), studio/index.html (new), tests/test_api.py (new),
  src/hydra_etudes/{__main__,config,design_loop,m1b_epanet,m3_loads,m5_rc_design,pipeline,ui_data}.py,
  config/{rc_design,ui_fr}.yaml (comment moved, labels), pyproject.toml, docs/PROGRESS.md
- Summary:
  1. FastAPI server (localhost only), JSON contract, `python -m hydra_etudes studio`; M1b/M3 export series, no formula changed.
  2. Fixed M5 wall band `ok`, stored as text "True"/"False" (a failing band would have displayed as passing).
  3. OPEN: M1 levels always use the config water depth 3.55 m, M2/EPANET the real geometry: levels are inconsistent for
     volumes other than the 100 m3 demo (500 m3: overflow 123.55 m in M1 vs 126.15 m). fastapi/uvicorn are not in CLAUDE.md's library list.
