# spec_00: General rules (read with every module spec)

## 1. Code system
- Default code system: **BAEL 91** (reinforced concrete) + **Fascicule 74** (water-retaining structures) + **NV65** (wind) + an **EC8-type** spectrum for seismic (Housner model for the water). This is what most French-speaking North/West African notes de calcul use (see tests/reference/SOURCES.md).
- Put `code_system: "BAEL91"` in config. Design the code so an `EC2` option can be added later (strategy pattern: `codes/bael91.py`, later `codes/ec2.py`). Never hardcode coefficients outside `config/*.yaml` or `codes/*`.

## 2. Units
SI internally: m, kN, kPa, MPa, kg, s, m³. Display units in the note may follow common practice (t, daN/m², cm²). Conversion only in output modules. 1 t = 10 kN (g = 10 for weights unless config says 9.81); **seismic uses g = 9.81 m/s²**.

## 3. Trace: the heart of "justification like a real note"
Every calculation step creates a `CalcStep` with:
| Field | Example |
|---|---|
| `id` | `M3.HOOP.B1` |
| `section` | `5.3.2` (number in the note) |
| `title` | `Traction annulaire – bande 1 (fond)` |
| `formula` | `T = γw · h · R` |
| `substituted` | `T = 10 × 3.55 × 3.00` |
| `value`, `unit` | `106.5`, `kN/ml` |
| `reference` | `Fascicule 74 / théorie des enveloppes minces` |
| `check` | `None` or `{"criterion": "As_prov ≥ As_req", "lhs": 7.70, "rhs": 6.46, "ok": true}` |
| `note` | free text: hypothesis or comment |

Rules:
- `substituted` is generated automatically from the formula + inputs (helper `trace.step(...)`), never typed by hand.
- Rounding only for display (3 significant figures, or 2 decimals for cm²).
- A module returns `(results_model, list[CalcStep])`.

## 4. What a real note de calcul contains (observed in public theses)
1. Cover page: project, owner, location, date, revision, author, checker
2. Introduction and description of the structure
3. Hydraulic part: population projection, needs, coefficients, capacity, levels (radier, overflow, fire reserve)
4. Hypotheses: standards, materials (fc28, ft28, fbu, σbc, fe, σs ELU/ELS, cracking class), loads, soil
5. Pre-sizing and geometry
6. Load take-down: weight of each element, total empty/full, centre of gravity
7. Wind study
8. Seismic study
9. Reinforcement of each element: dome/roof, ring beams, wall (by bands), bottom, support (shaft or columns+bracing), foundation
10. Stability: overturning, sliding, soil stress
11. Summary tables, drawings list, conclusion, references, annexes

Our generated note must follow this order (spec_outputs.md).

## 5. Checks
Every check: criterion text, left value, right value, unit, OK/NOT OK, margin %. The summary table at the end lists all checks.

## 6. Performance
Analytical formulas in plain Python/numpy. Full study < 10 s. No network calls in the engine.
