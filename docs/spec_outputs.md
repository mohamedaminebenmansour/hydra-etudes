# spec_outputs: drawing, quantities, note de calcul, Excel reports, pipeline

Read with spec_00 (§3 trace, §4 note order, §5 checks). Output modules only
format: they read `StudyResult` (inputs + trace + results) and
`config/outputs.yaml`. They never recompute engineering values. Unit
conversions for display (m3, kg, t, cm²) happen here only.

## 1. Pipeline: `pipeline.run_study(p: ProjectInput, out_root=...) -> StudyResult`
1. Materials `codes/bael91.materials()` (section 4, ids `M5.MAT.*`).
2. M1 `m1.run(HydraulicsInput.from_project(p))` (sections 3.1-3.8).
3. M2-M6 `design_loop.design_for_project(p)` (sections 5-10, 9.7).
4. M1b `m1b.run_demo(hi, m1_result, final_geometry)` (section 3.9).
5. `StudyResult.trace` = all steps (unique ids). `results` keys: `M1`, `M1b`,
   `M2`, `M3`, `M4`, `M5`, `M6`, `LOOP`, `hypotheses`, `files` (JSON dumps).
6. If `out_root` is not None, write `outputs/<slug>/` (slug = project name,
   lowercase ascii, non-alphanumerics -> `-`):

| File | Writer |
|---|---|
| `trace.json` | `{"steps": [...]}` (Trace.to_dict) |
| `results.json` | `StudyResult.to_dict()` without the trace |
| `plan_chateau.dxf` | m7_drawing |
| `quantities.xlsx` | m8_quantities |
| `rapport_epanet.xlsx` | report_xlsx.write_epanet |
| `structure_results.xlsx` | report_xlsx.write_structure |
| `note_de_calcul.docx` | m9_report (written last: it lists the other files) |
| `epanet/*`, `figures/*` | inp + PNG from M1b, shaft N/V/M PNG from M4 |

## 2. m7_drawing (ezdxf, units m, `$INSUNITS = 6`)
Exactly 6 layers (names/colours in config): `CONCRETE`, `REBAR`, `WATER`,
`AXIS`, `DIMENSIONS`, `TEXT`.
- Vertical section through the axis (x = radius, y = z, 0 = ground): raft,
  shaft, bottom slab, bottom ring beam, wall, top ring beam, roof (flat slab or
  dome arcs), both sides of the axis. Ground line and tower axis on `AXIS`.
- Water body (hatch) + water level line on `WATER`.
- Schematic bars (lines at the cover, from rc_design.yaml values carried in
  `results.hypotheses`) in wall, shaft, bottom slab and raft on `REBAR`, each
  labelled with the bar label of M5/M6 on `TEXT`.
- Linear dimensions on `DIMENSIONS`: D, Dr, Hw, tower height, total height.
- Level marks, title, `PROTOTYPE – NOT FOR CONSTRUCTION` on `TEXT`.
- Plan view of the raft and shaft (circles) to the right of the section.

## 3. m8_quantities (openpyxl, real formulas)
`quantities(results) -> {"concrete": rows, "steel": rows, totals}` (pure, also
used by the note). Workbook `quantities.xlsx`:
- `Concrete`: element, group, V [m3] (value), unit weight [kN/m3] (value),
  weight [kN] `=C*D`; total row `=SUM(...)`.
- `Steel`: module, element, bars, As_prov [cm²], steel [kg] (values); total `=SUM`.
- `Summary`: concrete total, steel total [kg] and [t] `=B/1000`, ratio
  [kg/m3] `=steel/concrete`, per group `=SUMIF(...)`: all formulas pointing to
  the two sheets.

- `cost(quantities, costs.yaml) -> (CostResult, steps)`: concrete + steel only, DEMO unit
  prices; ids `M8.COST.*`, section 11.6, `results["M8"]`.

## 4. report_xlsx
- `rapport_epanet.xlsx`: `Summary` (inputs + `=MIN/MAX/COUNTIF` over the node
  sheets with Pmin/Pmax), `Nodes_peak`, `Nodes_min` (status column
  `=IF(AND(pressure>=Pmin, pressure<=Pmax),"OK","NOT OK")`), `Links_peak`,
  `Tank_level`.
- `structure_results.xlsx`: `Combinations` (M3), `Shaft_NVM` (M4 sections),
  `Shaft_base`, `FE_check` (`=` difference columns), `Soil` (M6, status
  `=IF(sigma_ref<=q,"OK","NOT OK")`), `RC_elements` (M5 + raft,
  `=As_prov/As_req`), `Wall_bands`, `Checks` (all checks, `=IF` status).

## 5. m9_report: note de calcul (python-docx)
Generated only from `StudyResult` + `config/outputs.yaml` (labels). Watermark
text `PROTOTYPE` (VML in the header) on every page. Chapters in spec_00 §4 order:
1 cover page (project, owner, location, date, revision, author, checker);
2 introduction/description (text built from M2 results + element table);
3 hydraulics; 4 hypotheses (inputs, code system, materials steps, loads, soil);
5 geometry; 6 load take-down; 7 wind; 8 seismic; 9 reinforcement (+ loop);
10 stability; 11 summary (all checks table, quantities, drawings list,
conclusion, references).

Steps go to the chapter = first number of `section`, sub-headings by
`section` (names in config), sorted numerically; trace order inside. Each step:
- `id — title` (bold)
- formula
- `substituted = value unit` (check steps: substituted criterion)
- `Ref.: reference`
- check: `✔ OK` / `✘ NOT OK` with criterion and margin %; note in italics.
Every CalcStep id appears in the note.

## 6. Tests
docx contains every step id + watermark; xlsx cells hold formulas (`=`) and
open with openpyxl; dxf opens with `ezdxf.readfile` and has the 6 layers;
pipeline writes all files + trace.json; quantities totals by hand.
