# PROGRESS

## Done
- T0-T3: scaffold, trace v2 (+ `Recorder`), models, config loader, codes/bael91.py,
  validator + `python -m hydra_etudes validate`.
- T4 M1 hydraulics (§3.1-3.8). T5 M1b EPANET (§3.9). T6 M2 geometry (§5) + M3 loads
  (§6 take-down/hoop/combinations, §7 wind NV65 + periods, §8 Housner/EC8).
- T7 (Prompt 5): m4_structure.py `analyze_support(geom, loads, support_type)` (§9.5):
  statics N/V/M every 2 m for all combinations EMPTY/FULL, PyNite cross-check (base
  diff ~1e-10 %), P-Delta amplification (1.004), modal vs analytical, top displacement
  (0.6 mm << L/500), reactions, shaft_NVM.png; columns -> NotImplementedError.
  config/structure.yaml. 145 tests pass; validate unchanged (no M4 reference).

## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`.
- tests/reference = byte copy of the pack (never edit). Only exact RED fails.
  Adapters may return `_notes` / `_alternatives`.
- M1: Pn rounded; losses after Qp. M1b: wntr facts in module docstring.
- M2: z = 0 at ground; L_shaft = raft top -> slab underside. M3: masses in t
  (1 t = 10 kN); seismic arms to tank floor; impulsive Sd with q, convective Se 0.5 %.
- M4 load model = M3 exactly: tank weight/water/live at shaft top, shaft self weight,
  wind = M3 slices (point loads on the shaft, force + MZ at top above it), seismic
  as point forces mi·Sd (z_f+hi), ms·Sd (container centroid), mc·Se (z_f+hc);
  impulsive and convective FE cases combined by SRSS. Statics base == M3 table.
- PyNite 3.2.1 facts (probed): import `Pynite`; axial > 0 compression; node MZ =
  -h·FX transfers a force h above; self weight with rho = kN/m3; analyze_modal ->
  frequencies (Hz), mass = loads / gravity (we use gravity = 10 -> t).
- Modal check is FE vs Rayleigh-consistent analytic (top mass + 33/140 shaft mass):
  0.1 % diff. FE vs M3 (1/3 shaft mass) = -5.2 % empty / -2.9 % full, recorded as
  an explained difference (spec: "within 5 % or explained").
- Displacement: ELS2 FULL, linear, limit L_shaft/500 (structure.yaml).
- Runtime: M4 ~1 s (PyNite analyze + P-Delta); imports wntr+mpl ~3 s, Pynite 0.7 s.
- docs/spec_00, M1, M1b, M2, M3, M4 copied from the pack.

## Next
- Prompt 6: M5 RC design + M6 foundation (adapters ref_02 top_ring_beam, ref_03
  hoop_steel + circular plate), pipeline iteration.
