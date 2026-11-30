# PROGRESS

## Done
- T0-T3: scaffold, trace v2, models, config, bael91, validator (`python -m hydra_etudes validate`).
- T4 M1 (§3.1-3.8). T5 M1b EPANET (§3.9). T6 M2 (§5) + M3 (§6-8). T7 M4 shaft (§9.5.1-4).
- T8 (Prompt 6): m5_rc_design.py (§9.1 roof flat/dome, §9.2 ring beams, §9.3 wall hoop
  bands + watertightness + base bending, §9.4 bottom slab envelope, §9.5.5 shaft annular
  ELU by fibre integration, bars + steel kg), m6_foundation.py (§10.1 Dr iterations,
  §10.2 soil pressures, §10.3-10.4 overturning/sliding, §9.6 raft steel + punching),
  design_loop.py (M2->M6, max 10, §9.7). Demo: 2 iter., raft 7.20 -> 10.45 m, ~9.4 t steel.

## Decisions
- Ids `M<n>.<GROUP>.<item>`; section = note number; modules return (result, steps).
- substituted: floats 3 s.f. half-up, ints as-is, `×`, `≤`, `≥`; cm² display 2 dec.
- bael91 pure (`mat` required kwarg). tests/reference = pack byte copy; only exact RED fails.
- M1: Pn rounded; losses after Qp. M2: z = 0 at ground. M3: masses t (1 t = 10 kN).
- M4: load model = M3; fe=False = statics + analytic delta (loop). delta <= H_tower/500.
  Modal: PyNite + M3 lumped mass vs M3 (5 %); distributed mass vs Rayleigh, -5.2 % info.
- M5: FTP for water elements (hoop, wall bending, slab, rings), FP for roof/raft.
  Hoop As = max(Tu/fsu, T/sigma_s, e*ft28/fe) -> non-fragility governs the demo wall.
  Watertightness sigma_b = T/(e + n As_prov) <= 1.1 ft28 (TO CONFIRM). Wall base M
  from DEMO shell coefficient table. ELS bending design: bisection on cracked section.
  Shaft: parabola-rectangle + elastic-plastic steel, pivots A/B/C, x from -inf (pure
  tension) to +inf; As sized on base sections then all sections (+5 % steps).
  v1 simplifications in notes: bottom ring = hydrostatic hoop, slab on its edge.
- M6: raft + backfill added with factor G; M_raft = M_sb + V t_r. ACC accepts partial
  uplift (e <= Dr/4, EC7 effective area); ELS/ELU need e <= Dr/8, sigma 3/4 <= q.
- Loop: failing check id prefix -> dimension (+step); M6 raft fed back to M2; final
  run with full PyNite. Stops when nothing fails, nothing can grow, or at 10.
- Audit fixed (docs/AUDIT.md): trace, bael91, M1 (24-h balance `M1.CAP.R.00-23`, no I/O
  when cfgs passed), M1b (tank D/Hw from M2, L_min/L_max traced, grid factors in config).
  M2: element A/V/z steps + note table, Hw_exact, tower default + dome wind width in config.
  M3: combos traced (`COMB.<c>.<EMPTY|FULL>.*`); convective Vc/Mc/d_max use Sd(Tc) (eta
  0.5 %, q_c = 1, config); empty seismic Sd/M_raft traced; soil default in config. M4:
  N/V/M step per section, H/500, modal vs M3, `M4.DISP.` -> shaft t in loop. 205 tests.

## Next
- Remaining audit H: M5 slab/bottom ring, M6 raft steel + punching, M6 tests tautological.
- Prompt 7: outputs (DXF, Excel, Word note, EPANET/structure xlsx, pipeline).
