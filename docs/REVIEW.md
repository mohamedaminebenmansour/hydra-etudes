# Final review (2026-12-04)

PROTOTYPE – NOT FOR CONSTRUCTION. Scope: engine, design loop, pipeline, outputs, AI layer, Streamlit
app, API, Studio, repository. Status: **fixed** / **engineer** (to decide by the engineer) / **owner**
(to decide by the owner). No engineering formula, demo input or reference file was changed.
Tests of the fixes: `tests/test_review.py`. Line numbers are those of the reviewed version.

## Conclusion

- **The demo can be used** to show how a study is built: every number is traced to a formula, the
  same value is found in the trace, JSON, Excel and Studio, and a failed check is shown in red.
- **It cannot be used** to build, to price a tender, to submit for approval, or to compare real
  projects. "0 fail" means "passes the checks that are coded with DEMO values". Three things it does
  not cover are known to matter: E1 (pressures of a tower higher than needed), E2 (raft steel under
  earthquake) and E3 (water pressure on the wall during an earthquake).
- The demo project is tuned: two margins are almost zero (E10). Other projects often end with failed
  checks or a loop that does not converge. This is now shown, not solved.
- The AI text box has never been run against the real Claude API (O1).

## 1. Fixed

### High
| # | Finding | Evidence | Where |
|---|---|---|---|
| F1 | **Wrong green.** Bars that do not fit in the section were not a check. | 300, 500, 700 and 1000 m3 had 0 failed checks with elements "not OK". Now 13 traced checks `*.check_bars`; 300 m3 fails `M5.SLAB.sup.check_bars`, 1000 m3 also `M6.RAFT.bot.check_bars`. | m5_rc_design.py:256, design_loop.py:173 |
| F2 | **Streamlit calculated values the user did not choose.** A click on "Lancer l'étude" while the first page was still being drawn reset the fields not drawn yet: soil class A, or 0.00 for wind and earthquake. The next click used them. | 4 cold starts out of 4. In 1 of them the next two clicks ran with class A instead of B, all green: 7,207 kg of steel instead of 7,684. In the other 3 the form held zeros. After the fix: 12 clicks out of 12 right, same starts. | app.py:57-70, 98 |
| F3 | A tower far too high (2000 typed for 20.00) ran without end and blocked all later studies. | 1000 m did not finish; a case between 150 and 200 m did not finish in 60 s. Now refused in French (`input_limits`, see E12). | models.py:49, config/checks.yaml:11 |
| F4 | NaN levels were accepted: every comparison with NaN is false, so the input checks let them pass. Infinite values gave a raw error 500. | POST with NaN / 1e999 now gives 422 in French. | models.py:31, api.py:108 |

### Medium
| # | Finding | Where |
|---|---|---|
| F5 | A shear failure was shown on one face of the slab and on no face of the raft (Word, Excel). | m5_rc_design.py:1444, m6_foundation.py:571 |
| F6 | Excel status columns "Steel" and "Pressure" could say OK while the same element failed another check. New column "All checks (engine)". | report_xlsx.py:68 |
| F7 | The EPANET workbook holds two hours only: 16.48 / 22.25 m against 16.37 / 23.79 m over the day. The extremes of all hours are added. | report_xlsx.py:149 |
| F8 | No PROTOTYPE label in the Excel files, the `.inp`, the JSON files and the PNG figures. | report_xlsx.py:59, pipeline.py:159, m1b_epanet.py, m4_structure.py |
| F9 | The drawing of a failing design had no warning, and the governing top steel of the bottom slab had no label. | m7_drawing.py:176, 193 |
| F10 | An EPANET failure was hidden behind a Windows PermissionError; a file open in Word gave an unclear message. Now French messages (422, 409). | m1b_epanet.py:65, ui_data.py:125 |
| F11 | All names without Latin letters shared `outputs/study`; a study called "validation" wrote into the validation folder; very long names. | pipeline.py:33 |
| F12 | Streamlit had no listening address set (its default is every network interface). The Studio API accepted any Host header (DNS rebinding). | .streamlit/config.toml, api.py:193 |
| F13 | The views Livrables and Vérifications did not say that the loop had not converged; Livrables showed no red verdict. | studio/js/views/parts.js:16 |

### Low
- F14 Dead keys `structure:` and `stability:` in checks.yaml, listed as assumptions but read by no code: removed.
- F15 Label "Bande 10" over the title with 10 wall bands (studio/js/viz/rebar.js:33).
- F16 `python -m hydra_etudes demo` did not say when the loop had not converged (`__main__.py`).

F13, F15 were checked in the browser only: the Studio JavaScript has no test harness. F16 has no test.

## 2. To decide by the engineer (not changed)

### High
| # | Finding | Where |
|---|---|---|
| E1 | **A wrong green remains.** EPANET places the tank at the minimum level Cr (as in the spec), not at the height entered. With a 60 m tower it shows 23.8 m and "Pmax OK"; at the real height the same node would have about 63.8 m (estimate: + 40 m), above the limit of 60 m. A tower too low also passes EPANET (M1 does fail). | m1b_epanet.py:427 |
| E2 | Raft steel is designed for ELU and ELS only, not for the earthquake: 15.4 cm2/m provided, 14.4 to 23.0 needed by the side calculation (DEMO_DECISIONS.md §6). Punching also uses ELU only. | m6_foundation.py:476, 575 |
| E3 | The wall is designed for still water only, without the extra water pressure of an earthquake. | m5_rc_design.py (M5.WALL) |

### Medium
| # | Finding | Where |
|---|---|---|
| E4 | M1 always uses a water depth of 3.55 m from the config. For 500 m3 the real depth is 6.15 m: M1 gives the overflow at 123.55 m, the geometry at 131.15 m. No effect on the demo. | m1_hydraulics.py:512, config/hydraulics.yaml:70 |
| E5 | The wall base tables stop at Hw²/(D·e) = 16; above, the last value is used without a warning (16.15 at 700 m3, 19.56 at 2000 m3). | m5_rc_design.py:296 |
| E6 | No limit on the raft size: 60 kPa gave a raft of 37.7 m, 0.80 m thick, all green (run before F1, not repeated). | m6_foundation.py |
| E7 | The loop does not thicken an element whose bars do not fit: the study ends red. | design_loop.py:32, 173 |
| E8 | P-Delta is reported but not added to the moments: 1.004 in the demo, 1.09 at 80 m, 1.16 at 100 m. | m4_structure.py:547 |
| E9 | The extreme wind is calculated and used in no combination. | m3_loads.py:573 |
| E10 | Demo margins near zero: tower height 0.0 %, shaft bending 0.009 %. | DEMO_DECISIONS.md |
| E11 | DEMO choices to confirm: importance factor 1.0, q = 1.5, ag 0.10 g, partial uplift under ACC, fire reserve 30 m3, watertightness 1.1 ft28, unit prices, d = q·Sd·(T/2π)². | config/*.yaml |
| E12 | New DEMO input limits: population 1 to 10^7, volume 1 to 20,000 m3, tower 1 to 100 m. | config/checks.yaml:11 |
| E13 | Bottom slab 265 kg/m3; no hoop steel in the freeboard; openings ignored; 25 of 26 demo pipes below 0.5 m/s without a check. | M5, M1b |

### Low
- E14 Solver settings (5 % steel step, bisection count) and a note text "n = 15" are in the code
  (m5_rc_design.py:431, 1552, 1558). The scan found no standard coefficient in the code.

## 3. To decide by the owner

- O1 (medium) First run of the AI layer with a real key: never done.
- O2 (medium) Two studies with the same name overwrite each other: an older browser tab then downloads
  the newer files. A run stopped midway can leave old and new files together.
- O3 (low) CLAUDE.md does not list fastapi, uvicorn and six, which the project uses (pyproject.toml:16-24).
- O4 (low) `docs/controle/` and `docs/core/` belong to another project. NEXT_STEPS.md asks to move them,
  and mentions a Prompt 11 that is not here. There is no README.
- O5 (low) The note, the Excel files and the drawing are in English.
- O6 (low) The Studio loads Three, KaTeX and Plotly from a CDN: internet needed, no integrity hashes.
- O7 (low) A body that is not JSON gives "0 : valeur non valide". `.vscode/settings.json` is tracked.

## 4. What was verified, and how

**By running**
- 357 tests, `validate` PASS, `demo`: 1147 steps, 119 checks, 0 fail, raft 8.45 m (last run of this review).
- Demo values compared by script in trace, JSON, Excel and Studio JSON (concrete, steel, ratio, raft,
  checks, moments, steel areas); DXF raft diameter; bar labels and step ids in the Word file.
- About 45 other projects: small, large, tall, no earthquake, soft soil, failing, invalid.
- Studio in headless Edge, 1440×900: 12 views on 3 projects (demo, 2000 m3 failing, no earthquake),
  inspector links, presentation (13 scenes), reduced motion, HTML in a project name, PROTOTYPE label.
  No JavaScript error.
- Studio server: 127.0.0.1 only, path traversal 404, foreign Host 400. Streamlit: 7 tabs, no exception.

**Only by reading**: api, pipeline, serialize, ui_data, trace links, previews, ai_layer, M5, M6, output
writers; M1, M1b, M3, M4 in part. The formulas were not checked again one by one (AUDIT.md did it).

**Not reviewed**: real Claude API; the files opened in Word, Excel, EPANET or a CAD program (a file
locked by Word was simulated); other browsers; speed on a real graphics card; DEMO tables against
their published sources; the cause of the Vega "Infinite extent" warnings in the Streamlit console.
