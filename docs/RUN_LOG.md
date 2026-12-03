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
