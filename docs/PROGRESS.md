# PROGRESS

## Done
- T0-T3: scaffold, trace v2 (+ shared `Recorder`), models, config loader,
  codes/bael91.py, validator + `python -m hydra_etudes validate`.
- T4 M1 hydraulics (§3.1-3.8). T5 M1b EPANET (§3.9, Net1 validation, demo village).
- T6 (Prompt 4): m2_geometry.py (§5.1-5.2: D ratio + Fonlladosa, Hw, Hp, thicknesses,
  7 elements with volume/z/wind width; dome option) and m3_loads.py (§6.1 take-down,
  §6.2 hoop bands M3.HOOP.B<i>, §6.3 combinations EMPTY/FULL, §7 wind NV65 + periods,
  §8 Housner + EC8 spectrum). New config: geometry, loads, wind, seismic, combinations.
  ref_01/ref_04 100 %, ref_03 8/8 implemented green, ref_02 16/17. 132 tests pass.

## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`.
- tests/reference = byte copy of the pack (never edit). Only exact RED fails.
  Adapters may return `_notes` / `_alternatives` (validator names the closest).
- M1: Pn rounded; losses after Qp; Kmax_h α·β or Cp. M1b: wntr facts in module doc.
- demo_assumptions.yaml now only holds g (weights 10, seismic 9.81); old wind/seismic/
  load-factor blocks moved to their own files (one source per value).
- M2 z-axis: 0 at ground, tank floor at H_tower. Raft [-d, -d+t_r] -> shaft -> slab
  (+ bottom ring beam) -> wall -> top ring beam -> roof. L_shaft = raft top to slab
  underside (= H - t_b + d - t_r; spec wording "tower height - raft depth").
  Shaft D_ext = 0.6 D, raft D = 2 Ds (DEMO, resized in M6). Wall e from V table.
- M3: masses in t (1 t = 10 kN), so T = 2π√(m/K) with K in kN/m. Periods and Ti use
  K = 3 Eij I / L³ and m = container + 1/3 shaft. Seismic lever arms from raft top
  to tank FLOOR (water base), z_s = container centroid above the floor.
  Impulsive: design spectrum with q; convective: elastic, η(0.5 %) = 1.348.
  EMPTY seismic = structure mass only. ag = 0 -> info step, ACC combos skipped.
- Wind: q10 normal (project wind_q_kpa or config), numerical integration of
  qH(z)·Ks·Km·δ·β·Ct·width(z) from z = 0 to top; δ from H_top; normal + extreme.
- Hoop: default bottom_edge (closest to ref_02 thesis: +3.75 % vs mid -3.95 %).
- Combinations: N/V/M at shaft base and raft underside; water own factor (1.35 ELU).
- docs/spec_00, M1, M1b, M2, M3 copied from the pack.

## Next
- Prompt 5: M4 structure (shaft statics, PyNite cross-check, periods, diagrams).
