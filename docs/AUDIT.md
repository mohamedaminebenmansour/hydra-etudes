# AUDIT — code vs docs/spec_*.md (2026-11-30, audit only, no code changed)
Legend: OK = matches spec · DIFF = differs from spec · MISS = missing · priority H/M/L.
pytest: **175 passed, 0 skipped, 0 failed (9.3 s)**; after fixes 208 passed. Validator: ref_01/03/04 100 % green;
ref_02 100 % green with 1 INCONSISTENT (thesis storage sum) + 1 NOT-IMPL (V_tower_adopted, info).
## trace (spec_00 §3) + codes/bael91 (spec_M5 §1, ref_01)
| Item | Status | P |
|---|---|---|
| CalcStep fields, auto `substituted`, Check (lhs/rhs/unit/ok/margin %), unique ids, Recorder | OK | – |
| bael91: ft28, Eij, Evj, fbu (θ, γb dur/acc), σbc, fsu, σs FP/FTP, all from materials.yaml | OK | – |
| ~~Display rounding "2 decimals for cm²" not implemented; legacy `make_step` has no `section`~~ — DONE (`fmt_value`, `CalcStep.display`, `make_step(section=, note=)`) | OK | – |
| ~~bael91 calls `load_config` when `mat` is None (I/O in "pure" functions); unused EC2 blocks in materials.yaml~~ — DONE (`mat` required, EC2 keys removed) | OK | – |
## m1_hydraulics (spec_M1)
| Item | Status | P |
|---|---|---|
| Steps 1-11: Pn, needs, α·β + Cp, Qp, losses, hourly balance, V_reg/V_total, simplified, levels, pipes | OK | – |
| ~~`CAP.dV_plus/dV_minus` steps have empty inputs (`lambda: dvp`): 24-h table not traced~~ — DONE (24 steps `M1.CAP.R.hh`; dV± take `R_max`/`R_min` + source step in note) | OK | – |
| ~~`_levels` reloads checks/materials config even when `cfg` is passed~~ — DONE (`run(cfg=, checks=, materials=)`, `_levels` gets values, no I/O) | OK | – |
| ref_02 `hydraulics` adapter (`validation_registry.m1_hydraulics_adapter`): 6 exact items green | OK | – |
## m1b_epanet (spec_M1b)
| Item | Status | P |
|---|---|---|
| Part A Net1 EPANET vs WNTR; Part B 4×4 grid, pattern, DN sizing, tables, PNGs, .inp, 72 h option | OK | – |
| ~~Tank diameter from M1 `S` (√(4S/π)); spec says D from M2. No CalcStep for tank min/max level values~~ — DONE (`run_demo(geo=)`, D and Hw from M2, steps `M1b.EPA.D_tank/Hw_tank/L_min/L_max`) | OK | – |
| ref_04 adapter `validation_registry.m1b_epanet_validation` (EpanetSimulator vs WNTRSimulator, wntr 1.5.0 API checked): 4 items green | OK | – |
## m2_geometry (spec_M2)
| Item | Status | P |
|---|---|---|
| D by ratio + Fonlladosa (both recorded), Hw, Hp, e(V), dome f_d/R_d, rings, shaft, raft | OK | – |
| ~~Element centroids z and areas are not CalcSteps (spec §4 "areas, volumes, centroid")~~ — DONE (`EL.<el>.A`, `EL.<el>.V = A·t`, `EL.<el>.z`; `Element.area_m2`) | OK | – |
| ~~Shaft L = H − t_b + d_f − t_r (spec: tower height − raft depth); Hw also rounded up; no note table~~ — DONE (L kept, step note maps it to the spec wording; `GEO.Hw_exact` = 4V/(πD²) then `GEO.Hw` rounded only if `round_up_hw_m` > 0; `Geometry.characteristics_table()`) | OK | – |
## m3_loads (spec_M3)
| Item | Status | P |
|---|---|---|
| Take-down, G/zg empty+full, hoop bands (both conventions), NV65 wind, periods, Housner, spectrum, sloshing, ag=0 | OK | – |
| ~~Combination rows (N, V, M × EMPTY/FULL) produce **no CalcStep**~~ — DONE (`COMB.G_sb`, `COMB.<name>.<EMPTY|FULL>.{N_sb,V_sb,M_sb,N_raft,V_raft,M_raft}`) | OK | – |
| ~~Empty-tank seismic: Sd(T_empty) and M_raft_empty computed without CalcStep~~ — DONE (`SEIS.Sd_empty`, `SEIS.M_raft_empty`) | OK | – |
| ~~Convective uses elastic Se; spec writes Vc = mc·Sd(Tc), d_max with Sd~~ — DONE (`SEIS.Sd_c` = design spectrum with η(0.5 %) and `behaviour_factor_q_convective`; `SEIS.eta_i` for 5 %; field `Sd_c_m_s2`) | OK | – |
| ~~`TD.G_empty` / `TD.zg_empty` steps have no inputs~~ — DONE (inputs `W_<el>`, `z_<el>`, substituted) | OK | – |
## m4_structure (spec_M4)
| Item | Status | P |
|---|---|---|
| Statics every 2 m, PyNite cross-check < 1 %, reactions, P-Delta, modal, NVM PNG, columns → NotImplemented | OK | – |
| ~~Section table N/V/M not CalcSteps; `STAT.*_max` steps have `{}` inputs~~ — DONE (`STAT.<combo>.<case>.S<k>.<N\|V\|M>`, 432 steps with inputs; `_max` inputs = 12 base values) | OK | – |
| ~~Displacement limit uses L_shaft/500; spec says H/500~~ — DONE (`DISP.limit` = H_tower/500; `DISP.delta` analytic, `FE.check_disp` PyNite vs analytic) | OK | – |
| ~~Modal check is FE vs Rayleigh (33/140); spec: FE vs M3 T within 5 %~~ — DONE (`MODAL.check_<c>`: PyNite with M3 lumped mass vs M3, 0.0001 %; distributed-mass FE vs Rayleigh `check_rayleigh_<c>`, −5.2 % vs M3 reported `diff_dist_M3_<c>`) | OK | – |
| ~~Design loop runs `fe=False` → top displacement never checked inside the loop~~ — DONE (analytic δ checked with fe=False; `M4.DISP.` → shaft thickness in the loop) | OK | – |
## m5_rc_design (spec_M5)
| Item | Status | P |
|---|---|---|
| Hoop bands (ELU/ELS/min, 2 layers, σb watertightness), wall base table, rect. ELU/ELS, dome, shaft fibre ELU + ELS + τ | OK | – |
| ~~Bottom slab = circular plate on its edge; real support is the shaft at r ≈ 0.3 D~~ — DONE (`RingPlate`: exact axisymmetric plate on the shaft ring b = mean shaft radius, free edge + wall/rings/roof line load; enveloped with inner panel SS / fixed; FD cross-check 0.1 %) | OK | – |
| ~~Bottom ring T = γw·Hw·R·h_rb (guessed)~~ — DONE (T = V0·R from wall base shear table, flat slab has no thrust; bending M = \|Mt(a)\|·b from the slab on the shaft; As = (T + 2M/z_s)/σ) | OK | – |
| ~~τu check only on the shaft~~ — DONE (`WALL.base`, `SLAB`, `RING.top/bottom`, `RAFT` `.tau/.check_tau`; slabs/walls k = 0.07, BAEL A.5.2,2) | OK | – |
| ~~Ring `As_req` and ELS σs not explicit~~ — DONE (`As_req`, `As_prov` (bars in note), `check_As`, `sigma_s`, `check_sigma_s` per band and ring; `STEEL.total` inputs) | OK | – |
## m6_foundation (spec_M6)
| Item | Status | P |
|---|---|---|
| Raft + backfill, e, σmax/σmin/σ3/4, overturning, sliding, Dr iteration 0.25 m, punching | OK | – |
| ~~Raft steel: 1-D cantilever + SS plate~~ — DONE (same `plate_on_ring`, upward net pressure p_in / p_out, Mr/Mt, envelope) | OK | – |
| ~~Punching: Nu with raft + soil; single perimeter~~ — DONE (Nu = shaft only; uc = π(Ds_ext + h) + π(Ds_int − h), A_c deducted) | OK | – |
| ~~ACC accepts partial uplift~~ — DONE (default no uplift, e ≤ Dr/8 all combos, `check_uplift`; EC7 A' kept as config option). Demo raft 10.45 → 14.20 m (ACC2 FULL) | OK | – |
| ~~q_factor 1.33 / 1.5; iterations in one note~~ — DONE (q_factor 1.0 = spec; `ITER.<kk>` step per iteration; per-combination table `SOIL.<c>.<case>.*`, `STAB.<c>.<case>.FS_o/FS_s`) | OK | – |
## Hardcoded coefficients outside config/ or codes/
| Where | Literal | P |
|---|---|---|
| ~~m5 `_rect_bending`~~ | ~~α 1.25, z 0.4, clamp 0.5~~ — DONE (`rc_design.bending`) | – |
| ~~m5 `_Annulus.forces`~~ | ~~3h/7, parabola ², τ = 2V/A~~ — DONE (`shaft_integration.pivot_c_ratio/parabola_exponent/tau_k`) | – |
| ~~m6 `_evaluate`~~ | ~~`1.33 * q`~~ — DONE (`foundation.sigma_max_factor`) | – |
| ~~m2 dome~~ | ~~wind width `2/3 * d_roof`~~ — DONE (`roof.dome_wind_width_ratio`) | – |
| ~~m1b `_build`~~ | ~~ground variation `((3r + 7c) % 5 − 2)/2`, layout coords 2.5/2 × main length~~ — DONE (`grid.variation_factors`, `layout_xy_per_main_length` in epanet.yaml) | – |
| ~~design_loop~~ | ~~default q_adm 200 kPa~~ — DONE (`foundation.default_q_adm_kpa`) | – |
## Weak tests
| Test | Issue | P |
|---|---|---|
| ~~test_m6 tautological~~ — DONE (hand W, N, M, σ, FS at Dr 14.20; punching uc/A_c/Q_lim; raft p_in/p_out, Mr vs FD, τ) | – | – |
| ~~test_design_loop demo~~ | ~~snapshot, no hand calc~~ — DONE (hand N(Dr), M, e ≤ Dr/8: 13.95 fails, 14.20 OK; watertight σb 491.9 → 392.7 kPa at e 0.20 → 0.25) | – |
| ~~test_m5 shaft / annulus~~ | ~~no hand As shaft~~ — DONE (thin-ring plastic As_pl 133.7 cm² lower bound, engine 139.9 (+4.7 %); M_Rd = M_Ed 1 %; governing case now max M_Ed/M_Rd → ACC2 FULL) | – |
| ~~test_m4 modal~~ | ~~FE vs Rayleigh only; M3 difference snapshot~~ — DONE (hand T 0.3636/0.4837 s; PyNite base per combination within 1 % + hand ACC1 M; section steps hand N/M) | – |
| ~~test_m3 wind~~ | ~~M_shaft_base has no hand value~~ — DONE (analytic 565.9 kNm; empty seismic V/M hand values) | – |
| ~~test_m1b demo~~ | ~~no hand pressure/head-loss value~~ — DONE (MAIN H-W 2.44 m/km, head N11 = H_tank − 0.731 m) | – |
| test_smoke | only checks `__version__` | L |
