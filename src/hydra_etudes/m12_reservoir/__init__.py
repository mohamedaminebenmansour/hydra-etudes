"""M12 — Nouveau réservoir (spec_M12_nouveau_reservoir). PROTOTYPE, not for construction.

Step N1 (§1.1), elevated tank on columns + bracing rings:
- `columns_frame`: PyNite 3D frame (M4 v2): lateral stiffness for Housner, member envelopes,
  drifts, P-Delta, modal periods, column buckling lengths, lowest panel (no soft storey);
  `portal` = hand portal of ref_08.
- `columns_design`: RC design of the columns (circular, N + biaxial M, BAEL) and of the beams
  (bracing rings, ring beam under the tank, radial beams), called by M5.
- `columns_foundation`: footings + tie beams or ring raft, uplift of the windward column
  (the M6 of a columns support).
Step N2 (§1.2), ground / semi-buried circular tank (m2 GroundGeometry, support_type 'ground' or
'semi_buried', design_loop branch without M4):
- `ground_design`: M5 of the tank (roof, top ring, wall hoop + base bending with the shell tables
  scaled by the base fixity, backfill at rest K0 + groundwater when empty, partition of 2 cells);
  `hoop_base` = ref_08 ground_tank_hoop.
- `ground_foundation`: M6 (m6 soil_checks, raft = floor on the soil, uplift FS = G / U >= 1.1,
  settlement indication); `uplift_force`, `uplift_ok` = ref_08 uplift_semi_buried.
Step N3 (§1.3), durability and waterproofing, for the three types:
- `durability.run(design, hyd)`: cover, exposure, FTP summary, EN 1992-3 crack width (option, OFF),
  waterstops with lengths, puddle flanges, roof slope, ventilation, hatch / ladders, overflow
  capacity, drain time, columns staging (N1 checks reused + bracing ring stiffness); M12.DUR steps,
  note section 11.8. Called by the M12 workflow only (not by the demo shaft study).
Step N4 (§0 steps 1-4), from the need to the feasible types (`preliminary.run(path)`, demo input
data/demo/nouveau_reservoir.yaml):
- `intake`: questions of config/intake_reservoir.yaml (data), reservoir_project.yaml loader (every
  value sourced user / owner / plan / demo, ranges checked, missing = DEMO default listed);
- `need`: M1 need and capacity, adopted volume class, cells, M11 24 h simulation of the volume;
- `levels`: M1 radier / overflow levels, critical node from an M11 network, ground types' margins;
- `candidates`: feasible types with French reasons (config/reservoir_selection.yaml rules).
Step N5 (§2), cost model (`cost.run(design, durability_result)`, `cost.run_project(p)`): M8
quantities and cost (called) + formwork, earthworks, waterproofing, waterstop, equipment per DN,
access, site %; life-cycle over N years; cost per m3; steel ratios vs typical ranges (remarks).
Prices: costs.yaml `reservoir` (DEMO, TND). Called by the M12 workflow only.
Every function returns (result, list[CalcStep]); coefficients in config/columns.yaml,
config/ground_tank.yaml, config/durability.yaml, config/intake_reservoir.yaml and
config/reservoir_selection.yaml.
"""
