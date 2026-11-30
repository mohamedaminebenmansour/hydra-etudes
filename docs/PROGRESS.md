# PROGRESS

## Done
- T0-T2: scaffold, trace v2, models, cached config, codes/bael91.py (spec_M5 §1).
- T3 (Prompt V): validator + registry + `python -m hydra_etudes validate`.
- T4 (Prompt 2): m1_hydraulics.py (spec_M1), 62 CalcSteps §3.1-3.8, hydraulics.yaml.
- T5 (Prompt 3): m1b_epanet.py (spec_M1b). Part A `validate_network("Net1")`:
  EPANET vs WNTR diff 3e-5 m tank / 8e-5 m pressure, 0.06 s. Part B
  `run_demo(inp, res, out_dir)`: source + pump/gravity inlet, tank (Cr, D, Hw),
  4x4 looped grid, node tables peak/min hour, link table, tank series,
  demo_village.inp + 3 PNG, 8 CalcSteps §3.9. config/epanet.yaml (DEMO).
  ref_01, ref_04 100 %; ref_02 hydraulics green. 92 tests pass.

## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`.
- tests/reference = byte copy of the pack (never edit). Only exact RED fails.
- M1: Pn rounded; losses after Qp (capacity + pipes use totals); Kmax_h α·β or Cp.
- wntr 1.5.0 facts (probed): results SI; link headloss = gradient m/m (×1000 for
  m/km); EpanetSimulator leaves files at file_prefix -> temp dir; new models write
  .inp in GPM -> inpfile_units + write_inpfile(units="LPS"); needs `six`.
- M1b tank from M1: elevation Cr, Hw = CTP - Cr, D = sqrt(4S/pi) (M2 later).
- Inlet level switches (stop 0.95 Hw / start 0.60 Hw) on pump or inlet pipe, so
  "never overflows" is a real check. Pump = single-point curve at M1 inlet Q,
  H = CTP - H_src + dH_in(H-W) + margin. Pumping hours -> pump speed pattern.
- Grid: far corner = critical user level, ground drops towards the tank with small
  deterministic variation. Demand = Qmoy_j (spec) × M1 hourly pattern ×24/100.
  Grid DN: pass 1 at min DN 90, size each pipe on its peak flow (M1 select_dn),
  pass 2 final. Main/inlet DN from M1 outlet/inlet pipes. H-W, C from hydraulics.yaml.
- Link velocity_ok = None when idle; low grid velocities (< 0.5 m/s) shown in the
  table, not a CalcStep check (min DN governs in small villages).
- Runtime: run_demo ~0.6-0.8 s, but importing wntr + matplotlib costs ~3 s once
  per process (not counted in runtime_s).
- docs/spec_00, spec_M1, spec_M1b copied from the pack.

## Next
- Prompt 4: M2 geometry + M3 loads (adapters ref_03, ref_02 hoop/wind).
