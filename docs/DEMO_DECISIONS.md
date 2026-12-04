# DEMO DECISIONS (Step 2: realistic demo)

PROTOTYPE – NOT FOR CONSTRUCTION. Every value below is a DEMO choice, to confirm by the engineer.
All numbers were computed by the engine (tank 100 m³, floor at +20 m, shaft Ø 3.60 / 0.25 m,
soil class B, q_adm 200 kPa, wind 0.7 kPa, raft 0.80 m thick, underside at −2.00 m).
Sections 1 to 3 were written before any config value was changed.

## 1. Hydraulics: why two checks were red

| Case | P0 → Pn (25 yr) | V_reg | V_fire | V required | Tank | `check_volume` | `check_fire` |
|---|---|---|---|---|---|---|---|
| Old demo | 2500 → 4102 | 172.8 m³ | 120 m³ | 292.8 m³ | 100 m³ | fails | fails |
| New demo | 900 → 1477 | 62.2 m³ | 30 m³ | 92.2 m³ | 100 m³ | OK (8 % margin) | OK |

- **Volume**: 2500 inhabitants do not match a 100 m³ tank.
- **Fire level**: the check is correct. The top of the fire reserve is Cr + V_fire / S, with
  S = 100 / 3.55 = 28.17 m². With 120 m³: 120.00 + 4.26 = 124.26 m, above the overflow level
  123.55 m. A 120 m³ reserve cannot fit in a 100 m³ tank. With 30 m³: 121.07 m ≤ 123.55 m.
- **Fire reserve 30 m³** = 1 h × 30 m³/h, the order of magnitude used for a low-risk rural
  village. The former 120 m³ (2 h × 60 m³/h), if required, needs a separate ground reservoir.
  TO CONFIRM with the fire service.

## 2. Foundation: why the raft reached 14.20 m

Baseline: ag = 0.15 g, no uplift allowed in any combination (e ≤ Dr/8, s_min ≥ 0). The raft starts
at 7.20 m (2 × shaft diameter) and grows by 0.25 m steps. Pressures in kPa, N in kN, M in kNm.
FS = overturning safety factor (limit 1.5), computed for ELS and ACC only.

**Dr = 7.20 m (first iteration)**

| Combination | N | M | e (m) | e/Dr | s_max | s_min | FS | Fails |
|---|---|---|---|---|---|---|---|---|
| ELU1 EMPTY | 5080 | 0 | 0 | 0 | 124.8 | 124.8 | – | – |
| ELU1 FULL | 6435 | 0 | 0 | 0 | 158.1 | 158.1 | – | – |
| ELU2 EMPTY | 5080 | 889 | 0.175 | 0.024 | 149.0 | 100.5 | – | – |
| ELU2 FULL | 6435 | 889 | 0.138 | 0.019 | 182.3 | 133.8 | – | – |
| ELS1 EMPTY | 3756 | 0 | 0 | 0 | 92.3 | 92.3 | – | – |
| ELS1 FULL | 4760 | 0 | 0 | 0 | 116.9 | 116.9 | – | – |
| ELS2 EMPTY | 3756 | 593 | 0.158 | 0.022 | 108.4 | 76.1 | 22.82 | – |
| ELS2 FULL | 4760 | 593 | 0.125 | 0.017 | 133.1 | 100.7 | 28.91 | – |
| ACC1 EMPTY | 3756 | 9093 | 2.421 | 0.336 | 340.4 | −155.9 | 1.49 | pressure, e, overturning |
| ACC1 FULL | 4760 | 13348 | 2.804 | 0.389 | 481.2 | −247.3 | 1.28 | pressure, e, overturning |
| ACC2 EMPTY | 2958 | 9093 | 3.074 | 0.427 | 320.8 | −175.5 | 1.17 | pressure, e, overturning |
| ACC2 FULL | 3761 | 13348 | 3.549 | 0.493 | 456.6 | −271.9 | 1.01 | pressure, e, overturning |

**Dr = 14.20 m (final)**

| Combination | N | M | e (m) | e/Dr | s_max | s_min | FS |
|---|---|---|---|---|---|---|---|
| ELU1 EMPTY | 11687 | 0 | 0 | 0 | 73.8 | 73.8 | – |
| ELU1 FULL | 13042 | 0 | 0 | 0 | 82.4 | 82.4 | – |
| ELU2 EMPTY | 11687 | 889 | 0.076 | 0.005 | 77.0 | 70.6 | – |
| ELU2 FULL | 13042 | 889 | 0.068 | 0.005 | 85.5 | 79.2 | – |
| ELS1 EMPTY | 8651 | 0 | 0 | 0 | 54.6 | 54.6 | – |
| ELS1 FULL | 9655 | 0 | 0 | 0 | 61.0 | 61.0 | – |
| ELS2 EMPTY | 8651 | 593 | 0.069 | 0.005 | 56.7 | 52.5 | 103.6 |
| ELS2 FULL | 9655 | 593 | 0.061 | 0.004 | 63.1 | 58.9 | 115.7 |
| ACC1 EMPTY | 8651 | 9093 | 1.051 | 0.074 | 87.0 | 22.3 | 6.76 |
| ACC1 FULL | 9655 | 13348 | 1.383 | 0.097 | 108.4 | 13.5 | 5.14 |
| ACC2 EMPTY | 6873 | 9093 | 1.323 | 0.093 | 75.7 | 11.1 | 5.37 |
| ACC2 FULL | 7676 | 13348 | 1.739 | 0.122 | 96.0 | 1.0 | 4.08 |

**What fails at each iteration** (all ELU and ELS combinations pass from the start)

| Dr (m) | Failing combinations | Failing checks |
|---|---|---|
| 7.20 | ACC1 and ACC2, EMPTY and FULL | pressure/uplift, eccentricity, overturning |
| 7.45 to 8.70 | ACC1 and ACC2, EMPTY and FULL | pressure/uplift and eccentricity on all; overturning on a subset (last: ACC2 FULL) |
| 8.95 to 11.45 | ACC1 and ACC2, EMPTY and FULL | pressure/uplift, eccentricity |
| 11.70 to 12.45 | ACC1 FULL, ACC2 EMPTY, ACC2 FULL | pressure/uplift, eccentricity |
| 12.70 | ACC1 FULL, ACC2 FULL | pressure/uplift, eccentricity |
| 12.95 to 13.95 | ACC2 FULL only | pressure/uplift, eccentricity (at 13.95: e/Dr = 0.128, s_min = −1.1 kPa) |
| 14.20 | none | – |

**Conclusion.** The earthquake alone governs. For ACC2 FULL (0.8 G + E), M = 13 348 kNm against
593 kNm for wind. The soil is not overloaded at 14.20 m (96 kPa for 200 kPa allowed) and
overturning is satisfied from 8.95 m. The growth from 10.45 m (option a) to 14.20 m comes only from
the rule "no uplift, even under the accidental earthquake". In the engine, s_min < 0 is reported as a "pressure" failure.

## 3. Options compared

| Option | Raft Dr | Governing check (last one to fail, at Dr − 0.25 m) |
|---|---|---|
| Baseline: ag 0.15 g, no uplift | **14.20 m** | ACC2 FULL: no uplift, e = 1.782 > Dr/8 = 1.744 m |
| a) ACC partial uplift, EC7 effective area, e ≤ 0.25 Dr | **10.45 m** | ACC2 FULL: e = 2.604 > 0.25 Dr = 2.550 m |
| b) ag 0.10 g, no uplift | **11.95 m** | ACC2 FULL: no uplift, e = 1.487 > Dr/8 = 1.463 m |
| a + b) | **8.45 m** | ACC2 FULL: e = 2.137 > 2.050 m and N/A' = 214 > 200 kPa; ACC1 FULL: N/A' = 203 > 200 kPa |
| c) review of q and of the Housner combination | unchanged | no deviation from spec_M3 found |

Detail of c), seismic action recomputed independently from spec_M3 §4 (ag = 0.15 g, then 0.10 g):

| Item | spec_M3 | Engine |
|---|---|---|
| Behaviour factor | q = 1.5 (config) | q = 1.5 on the impulsive part; Ti = 0.441 s is on the plateau: Sd = ag S 2.5 / q = 2.943 / 1.962 m/s² |
| Convective part | damping 0.5 %; no separate q given | q = 1 (EC8-4, more severe), eta = 1.348, Tc = 2.594 s: Sd = 0.885 / 0.590 m/s² |
| Shear | V = √(Vi² + Vc²) | √(565.2² + 33.6²) = 566.2 kN; √(376.8² + 22.4²) = 377.5 kN |
| Moment at shaft base | M = √(Mi² + Mc²) | √(12870.6² + 789.0²) = 12 894.7 kNm; √(8580.4² + 526.0²) = 8 596.5 kNm |

The convective part adds less than 0.2 % to V and M. Using q = 1.5 for it too leaves the raft at
14.20 m (baseline) and 8.45 m (a + b). Nothing to correct.

**Decision (project owner): apply a + b.**

## 4. Applied values (all DEMO – to confirm by engineer)

| File, key | Old | New |
|---|---|---|
| ui_fr.yaml `demo_project.population` | 2500 | 900 |
| ui_fr.yaml `demo_project.seismic_ag_g` | 0.15 | 0.10 |
| hydraulics.yaml `fire_reserve_m3` | 120 | 30 |
| foundation.yaml `uplift_allowed.ACC` | false | true |
| foundation.yaml `core_ratio.ACC` | 0.125 | 0.25 |

ELS and ELU keep "no uplift" and e ≤ Dr/8.

## 5. Final demo results (`python -m hydra_etudes demo`)

- 1099 steps, 106 checks, 0 fail on the day of these decisions (before: 1101 steps, 110 checks,
  2 fail). Today 1147 steps, 119 checks, 0 fail: the 13 new checks say whether the chosen bars fit
  (docs/REVIEW.md F1); no result changed. The 4 checks that
  disappeared are the "no uplift" checks of the 4 ACC cases, which option a) replaces by the
  effective-area pressure check.
- Raft diameter **8.45 m**. Governing check: eccentricity, ACC2 FULL, 2.083 ≤ 2.1125 m (99 % used).
  Soil pressure ACC2 FULL: N/A' = 191.1 ≤ 200 kPa (96 %). Overturning 2.03 ≥ 1.5, sliding 5.66 ≥ 1.5.
- Required volume 92.2 m³ ≤ 100 m³; fire level 121.07 m ≤ 123.55 m.
- Validator: PASS, references unchanged.

## 6. Points the engineer must look at

1. **Raft steel does not see the earthquake.** M6 designs the raft with ELU and ELS pressures only
   (formula not changed here). For 8.45 m it provides 15.4 cm²/m at the bottom face (10 HA14).
   A side calculation with the same plate model and accidental material factors
   (γs = 1.0, γb = 1.15) gives 14.4 cm²/m with s_3/4, 17.5 cm²/m with N/A' and 23.0 cm²/m with
   s_max. "All checks green" therefore does not prove the raft steel under earthquake. The gap
   existed before (14.20 m raft: 28.3 cm²/m provided, 23.1 with s_3/4, 36.4 with s_max).
2. **Importance factor.** The demo uses γI = 1.0. With a + b and nothing else changed, γI = 1.2 gives
   a 9.45 m raft and γI = 1.4 a 10.20 m raft.
3. **Behaviour factor.** With a + b, q = 1.0 gives 10.45 m and q = 2.0 gives 7.70 m.
4. Population, fire reserve, ag and the uplift rule must come from the real project.
