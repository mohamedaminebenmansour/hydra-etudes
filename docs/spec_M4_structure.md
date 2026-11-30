# spec_M4: Structural analysis of the support

## v1: shaft (fût)
1. Statics: for each combination: `N = Σ vertical loads above section`, `V = Σ horizontal`, `M = Σ H · lever arm`, at sections every 2 m and at base (table N, V, M vs z, like real notes).
2. Verify with **PyNite** (`pip install PyniteFEA`, `from Pynite import FEModel3D`; check the import name in the installed version):
   - shaft = vertical member, fixed at base, annular section: `A = π (Re² − Ri²)`, `I = π (Re⁴ − Ri⁴)/4`, `J = 2I`
   - tank weight and wind/seismic forces applied as nodal loads at tank level (and distributed wind on the shaft)
   - `model.analyze()` (P-Delta option `analyze_PDelta()` for the full case), read member results (axial, shear, moment) per combination
   - **Test:** PyNite base results equal statics within 1 %
3. Modal: PyNite modal analysis (if available in the installed version) with lumped mass at top → first period; compare with `T = 2π√(m/K)` from M3 (within 5 %; the difference comes from the shaft's own distributed mass).
4. Displacement at top under wind (ELS): check `δ ≤ H/500` (config).
5. Output tables: section z, N, V, M per combination; reactions; displacement; periods; plus PNG diagrams of N, V, M along height (matplotlib), like the Robot diagrams in real reports.

## v2 (later): columns + bracing rings frame
`raise NotImplementedError("columns support: v2")` with a clean interface `analyze_support(geometry, loads, support_type)`.
