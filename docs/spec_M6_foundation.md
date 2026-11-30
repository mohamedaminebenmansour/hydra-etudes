# spec_M6: Foundation (circular raft) and global stability

## Inputs
q_adm (allowable soil pressure, config demo 0.2 MPa = 2 bar), embedment depth, soil unit weight, friction coefficient μ (config 0.5), safety factors (overturning 1.5, sliding 1.5).

## Checks for each combination (EMPTY + wind is usually critical for overturning; FULL + wind/seismic for soil pressure)
1. Raft weight + soil above it added to N.
2. Eccentricity `e = M / N`; core limit for circle `e ≤ D/8`.
3. Soil pressure (circular raft, diameter Dr): `A = π Dr²/4`, `W = π Dr³/32`
   - `σmax = N/A + M/W`, `σmin = N/A − M/W`
   - `σ(3/4) = (3 σmax + σmin) / 4 ≤ q_adm` (common French practice; config option to check σmax ≤ 1.33 q_adm)
   - If σmin < 0 → partial uplift: flag, require bigger raft (v1).
4. Overturning: `FS = M_stab / M_overturn = N · Dr/2 / M ≥ 1.5`
5. Sliding: `FS = μ N / V ≥ 1.5`
6. Iteration: if NOT OK, increase Dr by step (config 0.25 m) and recompute (record each iteration).
7. Raft reinforcement: circular plate loaded upward by soil pressure minus self-weight, with the shaft as a ring support; radial and tangential moments; section design as M5 §3; punching check under the shaft (BAEL A.5.2,4 type formula, config).

## Outputs
Table per combination: N, M, V, e, σmax, σmin, σ3/4, FS overturning, FS sliding, ✔/✘. Final raft dimensions and steel.
