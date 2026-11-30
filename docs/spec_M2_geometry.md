# spec_M2: Geometry and pre-sizing

## v1 shape (demo): cylindrical tank, flat bottom slab, flat or dome roof, on a cylindrical shaft (fût), circular raft.
(v2 later: bottom dome + cone (Intze type), columns + bracing rings.)

## Equations
1. Diameter: from `Hw/D` ratio (config, 0.5–0.7) → `D = (4V / (π · ratio))^(1/3)`, rounded up to 0.05 m; or the **Fonlladosa** rule if config says so: `D = 1.405 · V^(1/3)`. Record both.
2. Water height: `Hw = 4V / (π D²)`; freeboard f (config 0.3–0.5 m); wall height `Hp = Hw + f`.
3. Thicknesses (config min values, then checked in M5):
   - wall: `e = max(e_min, from watertightness check)` (start 0.20 m for ≤ 200 m³)
   - bottom slab, roof slab/dome (dome: rise `f_d ≈ D/10` to `D/8`, radius `R_d = (r² + f_d²)/(2 f_d)`, thickness 0.10–0.15 m)
   - ring beams top and bottom: b × h from config
   - shaft: D_ext, thickness 0.20–0.40 m, height = tower height − raft depth
   - raft: diameter, thickness (start from config, resized in M6)
4. Areas, volumes and centroid height of each element (needed by M3, M8).

## Outputs
`Geometry` with every element: name, dimensions, concrete volume, centroid z. Plus a table "Caractéristiques géométriques" for the note.
