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
Every function returns (result, list[CalcStep]); coefficients in config/columns.yaml and
config/ground_tank.yaml.
"""
