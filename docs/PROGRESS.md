# PROGRESS

## Done
- T0-T2: scaffold, trace v2 (step/check, substituted), models, cached config,
  codes/bael91.py aligned with spec_00 + spec_M5 §1.
- T3 (Prompt V): validator + registry + `python -m hydra_etudes validate`.
- T4 (Prompt 2): m1_hydraulics.py per spec_M1: `run(HydraulicsInput) ->
  (HydraulicsResult, steps)`, 62 CalcSteps sections 3.1-3.8 (needs, peak α·β
  and Cp, losses, 24 h balance table, simplified V, levels, 4 pipes),
  config/hydraulics.yaml (DEMO). ref_01 100 %, ref_02 hydraulics 6/6 exact
  green (storage_total orange as designed). 78 tests pass. M1 runs in ~30 ms.

## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`.
- BAEL FP = min(2/3 fe, 110√(η ft28)) (spec_M5 §1). g weights 10 / seismic 9.81.
- tests/reference = byte copy of the pack (never edit). Validator: exact RED
  fails; GREY = not implemented; adapter exception = RED with message.
- M1: Pn rounded to whole inhabitants (config round_population; thesis does it).
  Losses (20 % DEMO) applied AFTER Qp: capacity (V_reg) and pipes use
  Qmax_j_tot / Qp_tot; Qmax_j itself is without losses (matches ref_02).
- Kmax_h: both α·β and Cp recorded, config peak_method picks; adapter returns α·β.
  beta table lookup upper_row (thesis practice) or interpolate.
- Hourly balance: supply 100/N %/h from pumping_start_hour; dV- = |min(0, R)|.
- Levels need both ground levels (else skipped); Pmin from checks.yaml kPa /
  γw; S = V_given / Hw (Hw from config until M2 exists).
- Pipes: inlet Q = Qmax_j_tot/N_pump, outlet Qp_tot, overflow = inlet, drain
  V/(N_d·3600). Next DN by internal diameter; too large -> largest DN + note.
  Velocity checked on inlet/outlet only. Darcy (Swamee-Jain) or Hazen-Williams.
- YAML trap: keys like 10001_50000 parse as ints -> class names lt_10k, 10k_50k…
- Demo 100 m3 case: volume NOT OK (needs 293 m3) and fire reserve 120 m3 does not
  fit in 100 m3 -> both checks red. Correct for the DEMO values, to discuss.
- docs/spec_00 + spec_M1 copied from the pack; other specs still only in the pack.

## Next
- Prompt 3: M1b EPANET (wntr) + adapter ref_04.
