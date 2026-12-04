# spec_M10: Adduction / distribution pipe study from a longitudinal profile

Goal: from a surveyed longitudinal profile (CSV or DXF from Covadis) produce what a Tunisian design office or contractor produces for one pipe: hydraulic justification, equipment placement (ventouses, vidanges), pipe class (PN) choice, water hammer check, quantities, and the **profil en long drawing like PL-07**, plus the EPANET model. Read docs/TUNISIE_CONTEXTE.md for context.

## 1. Inputs
- Profile file: `data/real/zaghdoud_pl07_profile.csv` format: `point, pk_m, tn_m_ngt, projet_m_ngt, profondeur_m, source_note` (projet = pipe level used on the drawing; record in config whether it is the pipe axis or invert; default axis).
- Pipe: material PEHD PE100, DE, PN (catalogue in `config/pipes.yaml`).
- Scenario(s) (config/scenarios, all DEMO until the owner gives the real note): upstream piezometric level H0 (m NGT) or upstream tank (levels min/max), flow Q (L/s) or demand profile, downstream required pressure.
- Criteria from `config/network_criteria.yaml` (DEMO, Tunisia values from TUNISIE_CONTEXTE §3).

## 2. Pipe catalogue (config/pipes.yaml)
- PE100: MRS = 10 MPa, design coefficient C = 1.25 → σs = 8 MPa. PN = 20 σs / (SDR − 1) (bar). SDR11 → PN16, SDR17 → PN10.
- Wall thickness e per DE and SDR (EN 12201-2; verify against supplier catalogue). Known real values from the Zaghdoud acceptance PV: DE160 SDR11 e = 14.6 mm; DE200 SDR11 e = 18.2 mm.
- Internal diameter `Di = DE − 2e` (DE160 PN16 → 130.8 mm).
- Roughness ε (Colebrook) and Hazen-Williams C for PEHD (config, demo ε = 0.01 mm, C = 150).
- Hydrostatic test pressure check from a PV: `p = 2 σ e / (d − e)` (ref_06).

## 3. Hydraulics (steady state, each scenario)
1. Velocity `V = 4Q / (π Di²)`; check Vmin ≤ V ≤ Vmax (config).
2. Linear head loss: Darcy-Weisbach `J = f/Di · V²/(2g)`, f by Colebrook (iterative) and Swamee-Jain (record both, use Colebrook); alternative Hazen-Williams `J = 10.67 Q^1.852 / (C^1.852 Di^4.87)` (config choice, both recorded).
3. Singular losses: % of linear (config) or listed per fitting.
4. Hydraulic grade line (ligne piézométrique) at every profile point: `H(pk) = H0 − J·pk − singular(pk)`.
5. Static line: `Hs = H0` (or max upstream level).
6. Pressures at every point: `P_dyn = H − z_pipe`, `P_stat = Hs − z_pipe` (m and bar).
7. Checks: `P_dyn ≥ P_min_service` at delivery points; **`P_dyn > P_min_air` everywhere** (no sub-atmospheric pressure at high points; config, e.g. ≥ 2 m); `P_stat ≤ PN` (with config margin); flag the governing point.
8. If P_stat > PN: propose either a higher PN class from that PK onwards, or a **break-pressure tank (BC)** / pressure reducer (Red.P) at the PK where the static pressure reaches the limit (as on the Zaghdoud synoptic: BC, Red.P).
9. **EPANET cross-check:** build a WNTR model with one junction per profile point (elevation = z_pipe), pipes between them (length = Δpk, Di, roughness), reservoir at H0, demand Q at the end; run EpanetSimulator; difference in head at every node vs our calc < 1 % of total head loss (test).

## 4. Profile geometry checks
- Slope of each segment `i = Δz / Δpk`; classify RAMPE (rising) / PENTE (falling) like the drawing; group consecutive segments into the same "L = … m, P = … m/m" blocks the drawing shows.
- Minimum slope rule (config, Tunisia demo: 0.3 % rising, 0.6 % falling): flag flatter segments as "risque de poche d'air": remarks, not failures.
- Cover depth: `0.80 ≤ profondeur ≤ 1.50 m` (config); flag outside.
- Consistency: `|TN − projet − profondeur| ≤ 0.06 m` (data check; the PL-07 data passes).

## 5. Equipment placement (ventouses, vidanges)
- Work on the pipe line z(pk). Find local maxima and minima with a **prominence** threshold (config, demo 0.5 m) and a minimum spacing (demo 150 m).
- **Ventouse** at each retained high point and at sharp slope changes from rising to falling; also optional at regular spacing on long flat stretches (config).
- **Vidange** at each retained low point **that drains a section longer than L_min** (config, demo 300 m): Tunisian practice puts drains only at low points serving long sections.
- Output: table PK, point, type, z, reason. **Compare with the real placements** (ref_05): recall = share of real equipment matched by a proposal within ±60 m. Report extra proposals as "proposals for review", not errors.

## 6. Water hammer (analytical, v1)
- Wave celerity: `a = √( (K/ρ) / (1 + (K/E)·(Di/e)) )`, K = 2.2 GPa, E (PE100) from config (demo 1.1 GPa) → DE160 SDR11 ≈ 340 m/s (Tunisian studies often use 400 m/s; record both).
- Rapid closure (Joukowsky): `ΔH = a ΔV / g`. Slow closure (Michaud) if closure time T > 2L/a: `ΔH = 2 L V / (g T)`.
- Check `P_stat + ΔH ≤ PN × k_surge` (config, demo k = 1.25… engineer to confirm) and `P_dyn − ΔH ≥ −…` (cavitation flag).
- v2 later: transient simulation with **TSNet** (Python, built on WNTR) as optional cross-check.

## 7. Quantities
Length per DE/PN (+5 % config), trench excavation `width × depth × length` (width config 0.60 m), sand bed (config, rocky stretches only if known), backfill, number of ventouses/vidanges/chambers (chamber sizes config: 0.90 × 0.60 m), prices DEMO (TND).

## 8. Outputs
1. **DXF "profil en long" like PL-07** (ezdxf): horizontal scale 1/1000, vertical 1/100, plan de comparaison (PC) per sheet (multiple of 10 m, changes when the line leaves the frame), sheets of ~300–350 m ("Planche N° 01-20"), bands at the bottom: *Numéros des points TN, Altitudes TN, Altitude projet, Distances partielles TN, Distances cumulées, Profondeur, Pente*, slope blocks "RAMPE/PENTE L = … m P = … m/m", TN line, pipe line, HGL line (new: hydraulic info the real drawing doesn't show), equipment symbols with the legend of PL-07 (ventouse, vidange, OSS, OSD, BC, Red.P, RSP, SR), title "ADDUCTION PEHD DE 160 PN 16", "A partir du … vers …", cartouche. French labels from config.
2. Excel: profile table with hydraulics per point; equipment table; slope blocks; checks; quantities.
3. EPANET `.inp` of the pipe.
4. Note de calcul chapter "Étude de l'adduction" (same CalcStep traceability).
5. JSON for the Studio.

## 9. Tests
ref_05 (Zaghdoud PL-07, real data) and ref_06 (PEHD + PV checks) must be green; EPANET cross-check < 1 %.
