# spec_M1: Hydraulics (needs, capacity, levels, pipes)

## Inputs
population P0 (year Y0), growth rate τ (%/yr), horizon n (yr), dotation d (L/inhab/day), extra needs (equipment, schools, livestock…, m³/day), losses (%), Kmax,j, Kmin,j, α, β (or Cp formula), fire reserve (m³), pumping hours/day, ground level of tank site, level of critical user, minimum service pressure (m), losses to critical point, given tank volume and height.

## Equations (in this order, each one = one CalcStep)
1. Population at horizon: `Pn = P0 · (1 + τ)^n`
2. Domestic need: `Qdom = Pn · d / 1000` (m³/day)
3. Average daily need: `Qmoy,j = Qdom + Σ extra needs`
4. Max / min day: `Qmax,j = Kmax,j · Qmoy,j`, `Qmin,j = Kmin,j · Qmoy,j`
5. Hourly peak coefficient (two methods, config chooses, both recorded):
   - `Kmax,h = α · β` (α from config, β from population table in config)
   - `Cp = 1.5 + 2.5 / √Qmoy` (Qmoy in L/s), capped
6. Peak flow: `Qp = Kmax,h · Qmax,j / 24` (m³/h) and in L/s
7. Losses: `Q_total = Q · (1 + losses)`
8. **Capacity by hourly balance method** (main method in real notes):
   - hourly consumption % of Qmax,j from a 24-value distribution table in config (depends on population class)
   - supply % per hour (pumping 24 h or N h)
   - cumulative difference → `ΔV+ max` and `|ΔV− max|`
   - `V_reg = (ΔV+max + |ΔV−max|) / 100 · Qmax,j`
   - `V_total = V_reg + V_fire` (fire reserve from config, e.g. 120 m³; 0 allowed)
   - Output a table of the 24 hours (hour, consumption %, supply %, surplus, deficit, cumulative): this table appears in real notes.
   - Compare with the given volume: OK / NOT OK, and say what share is assumed in another reservoir.
9. Simplified method (alternative, recorded for comparison): `V = k · Qmax,j` (k from config, e.g. 0.25–0.5).
10. **Levels**:
    - Radier level: `Cr = CTN_critical + Pmin + ΣΔH`
    - Tank height above ground: `Hs = Cr − CTN_tank`
    - Overflow level: `CTP = Cr + Hw`
    - Fire reserve level: `C_fire = Cr + V_fire / S`
11. **Pipes** (inlet, outlet/distribution, overflow, drain):
    - Diameter from flow and chosen velocity: `D = √(4Q / (π V))`, choose next standard DN from config list, recompute actual velocity
    - Velocity check `Vmin ≤ V ≤ Vmax` (config)
    - Head loss: Darcy-Weisbach `ΔH = f · L/D · V²/(2g)` with Swamee-Jain `f = 0.25 / [log10(ε/(3.7D) + 5.74/Re^0.9)]²`; also Hazen-Williams (config choice)
    - Overflow pipe sized for max inlet flow; drain pipe sized to empty the tank in N hours (config): `Q_drain = V / (N·3600)`.

## Outputs
`HydraulicsResult`: Pn, Qmoy,j, Qmax,j, Qmin,j, Kmax,h, Qp, hourly table, V_reg, V_total, check volume, levels, pipe table (role, Q, DN, V, ΔH, check).

## Reference tests
tests/reference/ref_02_sidi_khouiled_1000m3.yaml (section hydraulics) must be green.
