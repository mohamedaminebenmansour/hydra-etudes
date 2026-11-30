# PROGRESS

## Validation (2026-11-30): modules 1-6 validated
- pytest 208 passed. Validator PASS, 0 exact RED: ref_01 19 OK, ref_02 17 OK + 1 INCONS
  (thesis storage sum) + 1 NOT-IMPL (info), ref_03 10 OK, ref_04 4 OK.
- AUDIT.md: no H/M open (only L: test_smoke).

## Done
- T0-T3: scaffold, trace v2, models, config, bael91, validator (`python -m hydra_etudes validate`).
- T4 M1 (§3.1-3.8). T5 M1b EPANET (§3.9). T6 M2 (§5) + M3 (§6-8). T7 M4 shaft (§9.5.1-4).
- T8: m5_rc_design.py (§9.1 roof, §9.2 rings, §9.3 wall hoop + watertightness + base
  bending, §9.4 slab, §9.5.5 shaft fibre ELU, bars + kg), m6_foundation.py (§10.1 Dr
  iterations, §10.2-10.4 soil/overturning/sliding, §9.6 raft steel + punching),
  design_loop.py (M2->M6, max 10, §9.7). Demo: 2 iter., raft 7.20 -> 14.20 m, ~16.0 t steel.

## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`; cm² display 2 dec.
- bael91 pure (`mat` required kwarg). tests/reference = pack byte copy; only exact RED fails.
- M1: Pn rounded; losses after Qp. M2: z = 0 at ground. M3: masses t (1 t = 10 kN).
- M4: load model = M3; fe=False = statics + analytic delta (loop). delta <= H_tower/500.
  Modal: PyNite + M3 lumped mass vs M3 (5 %); distributed mass vs Rayleigh, -5.2 % info.
- M5: FTP for water elements, FP for roof/raft. Hoop As = max(Tu/fsu, T/sigma_s, e ft28/fe)
  (non-fragility governs demo); sigma_b = T/(e + n As_prov) <= 1.1 ft28 (TO CONFIRM).
  Wall base M, V0 from DEMO shell tables. ELS bending: bisection on cracked section.
  Shaft: parabola-rectangle + elastic-plastic steel, pivots A/B/C, As on base then all.
  Slab + raft: `RingPlate` (exact axisymmetric plate on the shaft ring, free edge, line
  load), enveloped with inner panel SS/fixed; FD cross-check 0.1 %. Bottom ring T = V0 R
  + M = |Mt(a)| b, As = (T + 2M/z_s)/sigma. tau limit 0.07 fc28/gb for slabs/walls.
- M6: raft + backfill with factor G; M_raft = M_sb + V t_r. Spec v1: sigma 3/4 <= q_adm,
  e <= Dr/8, s_min >= 0 for all combos (EC7 uplift = config option, off).
- Loop: failing check id prefix -> dimension (+step); M6 raft fed back to M2; final
  run with full PyNite. Stops when nothing fails, nothing can grow, or at 10.
- All audit H/M items fixed (details in docs/AUDIT.md). Shaft governing case reported =
  max M_Ed/M_Rd (was max M); hand As shaft lower bound = thin-ring plastic (+4.7 %).

## Next
- Engineer to confirm: wall base shear/moment tables, watertightness 1.1 ft28, raft 14.2 m.
- Prompt 7: outputs (DXF, Excel, Word note, EPANET/structure xlsx, pipeline).
