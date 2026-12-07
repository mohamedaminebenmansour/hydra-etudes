"""M12 — Nouveau réservoir (spec_M12_nouveau_reservoir). PROTOTYPE, not for construction.

Step N1 (§1.1), elevated tank on columns + bracing rings:
- `columns_frame`: PyNite 3D frame (M4 v2): lateral stiffness for Housner, member envelopes,
  drifts, P-Delta, modal periods, column buckling lengths, lowest panel (no soft storey);
  `portal` = hand portal of ref_08.
- `columns_design`: RC design of the columns (circular, N + biaxial M, BAEL) and of the beams
  (bracing rings, ring beam under the tank, radial beams), called by M5.
- `columns_foundation`: footings + tie beams or ring raft, uplift of the windward column
  (the M6 of a columns support).
Every function returns (result, list[CalcStep]); coefficients in config/columns.yaml.
"""
