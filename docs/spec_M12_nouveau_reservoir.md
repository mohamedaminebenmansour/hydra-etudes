# spec_M12: New reservoir from scratch, at minimum cost, fully justified

Goal: from a need ("a reservoir for this village / this network") the engine designs, compares and justifies reservoir variants like a bureau d'études, and proposes the **cheapest design that passes every check**, with the complete justification file. The engineer reviews and signs. PROTOTYPE – NOT FOR CONSTRUCTION.

Reuse everything that exists (M1 hydraulics, M11 demand / reservoir behaviour / pumping, M2–M9 tank engine, design_loop, trace, validator, Studio). Never duplicate a formula.

## 0. The workflow (what a bureau d'études does, automated)
| # | Step | Output | Module |
|---|---|---|---|
| 1 | **Intake**: guided questions (see spec_M12_llm §2) | `reservoir_project.yaml` with every input sourced (user / owner / DEMO) | M12.intake |
| 2 | **Need and capacity**: demand, behaviour over 24 h, fire / safety reserve, number of cells | Required useful volume + table + chart | M11 demand + reservoir_behaviour |
| 3 | **Levels**: radier level from the network (min pressure at the critical node + losses), overflow, ground level of the site | Required radier level → height above ground → decides ground / elevated | M1 + M12.levels |
| 4 | **Type candidates**: ground circular, semi-buried circular, elevated on shaft, elevated on columns + bracing (4/6/8 columns, vertical or inclined) | List of feasible types with reason | M12.types |
| 5 | **Variant generation** per type: geometry grid (H/D ratio, thicknesses, column count, bracing levels, raft size), materials (C25/C30, FeE400/FeE500) | 100–2,000 variants | M12.variants |
| 6 | **Full calculation** of each variant: loads, structure, RC, foundation, all checks (existing engine + new supports) | Pass / fail + margins | M2–M6 + M12.supports |
| 7 | **Cost**: quantities × unit prices (BPU, config) + equipment + earthworks + **life-cycle** (maintenance, waterproofing renewal, inspections over N years) | First cost and life-cycle cost per variant | M8 + M12.cost |
| 8 | **Selection**: keep compliant variants, rank by cost, show the Pareto front (cost vs minimum margin), pick top 3 | Ranking table + chart | M12.optimise |
| 9 | **Sensitivity** of the top 3: soil −25 %, ag +0.05 g, wind +20 %, prices ±20 % | Robustness table | M12.sensitivity |
| 10 | **Justification file**: note de calcul of the chosen variant, comparison of the 3 finalists, "why this one", list of DEMO values, risk checklist, drawings, BOQ, estimate | Word + Excel + DXF + JSON | M9 + M12.report |
| 11 | **Engineer review pack**: checks with smallest margins, DEMO values to confirm, questions | One-page review sheet | M12.review |

## 1. New structural parts to build
### 1.1 Elevated tank on columns + bracing rings (M4 v2: remove the NotImplementedError)
- Geometry: n columns (4, 6, 8) on a circle, vertical or inclined (batter, top radius < base radius), k bracing ring levels, ring beam under the tank, radial beams under the bottom slab (like the photo: Y corbels).
- Analysis with **PyNite** 3D frame: columns and beams as members, fixed or pinned bases (config), tank as rigid diaphragm (master node or stiff members), loads from M3 (full / empty, wind, seismic Housner masses at their heights), P-Delta for FULL, modal analysis → period used in Housner instead of the shaft formula.
- Wind and seismic in the most unfavourable directions (0° and 180°/n).
- Results per member: N, V, M, envelopes; drifts; buckling length of columns between rings.
- RC design: columns (N + biaxial M, slenderness per BAEL/EC2 config), ring and radial beams (M, V), joints detailing notes.
- Foundations: isolated footings per column with tie beams, or one ring/raft (choice in variants), uplift of the windward column under EMPTY + wind/seismic.
- Known weak point (literature): damage concentrates in the bottom staging panel → specific check of the lowest panel and a "regularity" rule (no soft storey).

### 1.2 Ground / semi-buried circular reservoir (new type)
- Wall on raft, roof slab or dome; walls with hoop tension and base moment (fixed / pinned / sliding base options, existing shell coefficient tables), backfill earth pressure on the outside for semi-buried (EMPTY case, at rest K0 from config).
- **Uplift (flotation) check** when empty with groundwater: `FS = G / (γw · A · h_submerged) ≥ 1.1` (config).
- Soil pressure, settlement indication (config modulus), raft design.
- Cells: 1 or 2 (partition wall) from config / capacity rule.

### 1.3 Waterproofing and durability checks (from real pathologies)
Each becomes a CalcStep with a check or a construction rule written in the note:
- Steel stress FTP / crack width (EN 1992-3 class option) for water-retaining faces.
- Concrete cover ≥ config (water side), exposure class, cement content / w/c (rule).
- Waterstop at every construction joint (wall–raft, wall–roof), listed with lengths in the BOQ.
- Pipe penetrations with puddle flanges (inlet, outlet, overflow, drain).
- Roof: slope ≥ config, waterproofing area, ventilation, access hatch, internal ladder.
- Overflow capacity ≥ max inlet flow; drain time ≤ config hours.
- Elevated: no soft storey, column buckling, minimum bracing stiffness.
- Steel (if a steel option is added later): shell buckling at first filling.

## 2. Cost model (config/costs.yaml, all DEMO until replaced by a real BPU)
- Unit prices: concrete per class (supplied + placed), steel per kg, formwork per m² (flat / curved), excavation, backfill, waterproofing per m², waterstop per m, hydraulic equipment (per DN), ladder / hatch / railing, site installation %.
- Life-cycle (N years config, default 30): inspection per year, waterproofing renewal every X years, crack repair allowance (% of first cost per year, higher for lower margins), cleaning.
- Output: first cost, life-cycle cost, cost per m³, steel ratio kg/m³ per element (sanity check vs typical ranges in config).

## 3. Optimiser
- Exhaustive grid for small spaces; Latin Hypercube sampling + local refinement for large spaces (numpy only).
- Every variant = one full engine run (no shortcut formulas for checks). Cache by input hash.
- Speed target: ≥ 10 variants/s for the shaft type; parallel processes (multiprocessing, config workers).
- Outputs: ranking (top 20), Pareto (cost vs min margin), why each rejected family failed (counts by failing check), the cheapest per type.
- Validation property: the optimiser's best variant must cost ≤ the demo design of the same capacity and pass all its checks; and for the friend's reservoirs (later), their real design must be found among the compliant ones (or the failing check explained).

## 4. Studio
Group **"Nouveau réservoir"**: Questions (intake), Besoin & niveaux, Types possibles, Variantes (scatter cost vs margin, filters), Comparaison des 3 finalistes (side by side), Variante retenue (3D view: shaft or columns, rotating; click an element → its checks), Sensibilité, Risques & durabilité, Revue ingénieur, Livrables. Presentation chapter 60 s.

## 5. Tests
- ref_08 (hand values + properties) green.
- PyNite columns frame vs hand portal case < 2 %.
- Optimiser: same seed → same result; best ≤ demo cost; all top 3 pass all checks.
