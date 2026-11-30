# spec_M3: Loads (load take-down, wind NV65, seismic Housner)

## 1. Load take-down (descente des charges)
- Unit weights from config: RC 25 kN/m³, water 10 kN/m³ (option +20% hydrodynamic factor used in some notes, flag in config), waterproofing, roof live load (e.g. 1.0 kN/m²), walkway live load.
- Table per element: volume, unit weight, weight (kN and t), z centroid.
- Totals: `G_empty`, `W_water`, `G_full = G_empty + W_water`; centres of gravity `z_g,empty`, `z_g,full`.

## 2. Hydrostatic action on wall
- Pressure `p(z) = γw · (Hw − z)`
- Wall split into **1 m bands** from the bottom (config band height). For each band i, at the band's lower edge (conservative, config option "mid-band"):
  `T_i = γw · h_i · R_int` (kN/m per metre of height), where h_i = depth of water at that level, R_int = internal radius.
- This band table is exactly what real notes show (band, h, T, As_req, bars chosen).

## 3. Wind (NV65)
- `q_10` (normal) from config (region), extreme = 1.75 × normal
- Height factor: `q_H / q_10 = 2.5 · (H + 18) / (H + 60)` (H in m)
- Site `Ks`, mask `Km`, size effect `δ` (from config table vs largest dimension), dynamic `β = θ(1 + ξ τ)` (config, default 1.0 for demo), drag coefficient `Ct` for cylinders (config, e.g. 0.55–0.6 depending on slenderness γ0)
- Force per metre: `t(z) = q_H(z) · Ks · Km · δ · β · Ct · D_ext(z)`
- Integrate along height → base shear `V_w` and overturning moment `M_w` at shaft base and at raft underside. Compute for **empty** and **full** (same wind, different stabilising weight).
- Record periods `T = 2π √(m / K)` (shaft cantilever `K = 3EI/L³`) for empty and full.

## 4. Seismic (Housner two-mass model, EC8-4 style)
Water mass m = ρ V. With H = Hw, D = internal diameter, R = D/2:
- `mi/m = tanh(0.866 D/H) / (0.866 D/H)`
- `mc/m = 0.23 · (D/H) · tanh(3.68 H/D)`
- `hi = 0.375 H` (valid H/D ≤ 0.75; else use config table)
- `hc = H · [1 − (cosh(3.68H/D) − 1) / ((3.68H/D) · sinh(3.68H/D))]`
- Convective: `ωc² = (1.841 g / R) · tanh(1.841 H / R)`, `Tc = 2π / ωc`
- Impulsive: `ms = m_container + 1/3 m_shaft`, `Ks = 3 E I / L³` (L = height from raft to tank bottom, E = Eij from M5 materials), `Ti = 2π √((mi + ms) / Ks)`
- Spectrum (config): EC8 type 1 elastic, `ag`, soil class S, TB, TC, TD, damping η: 5 % impulsive, 0.5 % convective; behaviour factor q (config, e.g. 1.5 for elevated tanks)
- `Vi = (mi + ms) · Sd(Ti)`, `Vc = mc · Sd(Tc)`, `V = √(Vi² + Vc²)`
- Moments at base of shaft: `Mi = mi (L + hi) Sd(Ti) + ms (L + z_s) Sd(Ti)`, `Mc = mc (L + hc) Sd(Tc)`, `M = √(Mi² + Mc²)`
- Sloshing wave height: `d_max = 0.84 · R · Sd(Tc)/g` (check vs freeboard)
- If `ag = 0` (zone 0) → record "pas d'action sismique" and skip.

## 5. Combinations (config, BAEL style)
- ELU: `1.35 G + 1.5 Q` (water as Q or as G: config; real notes often take water with 1.35 or 1.2 factor, record choice), `1.35 G + 1.5 Q + 1.5 W` variants
- ELS: `G + Q`, `G + Q + W`
- Accidental: `G + Q ± E`, `0.8 G ± E`
- Cases **EMPTY** and **FULL** always both.
Output: table combination × (N, V, M) at shaft base and raft underside.
