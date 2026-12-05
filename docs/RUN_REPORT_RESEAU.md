# RUN REPORT: réseau module (M10), pipe profiles of the project

**PROTOTYPE – NOT FOR CONSTRUCTION.** Fresh run of 2026-12-05, after the final review (step R8).

> **H0 (upstream head), Q (flow) and the valve closure times are DEMO values. They are not in the drawings.** Every pressure and water hammer verdict below, green or red, is therefore an **example**, not a conclusion.
> What is real: lengths, levels, depths, DE, PN and equipment, read on the PDFs.

## 1. What was built
1. **Reading of the drawings**: `import-pl` reads the « profil en long » PDFs (text, no OCR) and checks each value against the others of the sheet. `import-dxf` reads a plan in DXF.
2. **Calculation of one pipe**: head loss (Colebrook), ligne piézométrique, static and dynamic pressure at each point, PN check, BC / réducteur proposal, EPANET control, slopes RAMPE / PENTE, cover, ventouses and vidanges, coup de bélier, quantities and DEMO cost.
3. **Files for each pipe**: DXF profil en long (A3 sheets), Excel, note de calcul (Word), EPANET `.inp`, chart.
4. **Batch**: all the pipes in 28 s, one synthesis (`reseau-synthese.xlsx`). **Hydra Studio**, section « Réseau »: 7 views.

## 2. Comparison with the real references
- ref_05 (PL-07: geometry, slope blocks, equipment, hydraulics, water hammer): **33 / 33** ; ref_06 (PEHD PE100: PN, diameters, acceptance report): **12 / 12**
- The hydraulic and water hammer values of ref_05 were calculated by hand with the same DEMO H0 and Q. They prove the arithmetic, not the real network.

## 3. PL-07 (OSD-6 → OSS-12, DE 160 PN 16)
| Result | Value | Limit | Verdict (DEMO) |
|---|---|---|---|
| Inputs | 5940 m, 235 points ; H0 = 452 m NGT, Q = 8 L/s, instantaneous closure | | **DEMO** |
| Velocity | 0.595 m/s | 0.4 to 1.2 | OK |
| Head loss (5 % singular included) | 16.67 m | | |
| Static pressure max | 8.74 bar | PN 16 | OK |
| Dynamic pressure min (at the end, OSS-12) | 11.40 m | 10 m | OK, small margin |
| EPANET difference | 0.47 % | 1 % | OK |
| Water hammer, max pressure | 10.81 bar (surge 20.7 m, 341 m/s) | 20 bar | OK |
| Water hammer, min pressure | −9.30 m | −7.40 m | **NOT OK** |
| Minimum closure time | 38 s | | to respect |
| Pipe / excavation / backfill ; cost with invented prices | 6237 m / 4381 m³ / 4261 m³ ; 451,981 TND | | DEMO |

- **Small margin**: 1.40 m only. The pipe between BC2 and OSD-6 is not counted: if it is longer than about 500 m (same pipe, same flow), the service pressure fails. It also fails above about 8.4 L/s.
- **PN**: PN 10 would be enough with these DEMO values (surge: 101 % of the PN, accepted only by the DEMO coefficient k = 1.25). Why PN 16 was chosen is a question for the owner.
- **Slopes and cover**: 114 straight blocks, 5 (346 m) flatter than 0.3 % rising / 0.6 % falling; 1 point deeper than 1.50 m, none shallower than 0.80 m.
- **Equipment against the real drawing**: the 9 real ones are found (5 ventouses, 4 vidanges, recall 100 %). 15 are proposed, so 6 are to examine (precision 60 %).
- **ref_05 against the PDF**: three equipment positions of ref_05 differ from the PDF by 5 to 42 m, and OSS-10 by about 165 m. Our proposals fall on the PDF positions. ref_05 was not changed.
- **Our drawing against the real one**: same number of sheets (20), not the same cuts. No plan view (no coordinates): the ligne piézométrique takes its place. Three pressure bands are added.

**Independent check**: PL-07 was calculated again by a separate script that does not use the engine (own friction solver, own sums and search of high points). The values of the table (EPANET apart) are equal. Pressures and surges of the 30 profiles were recalculated in the same way: no difference.

## 4. The 30 profiles
Total 47,429 m; about 41,803 m when the common stretches of the two PL-06 PDFs count once. EPANET difference: 0.48 % at most.
A = `PL-06_1.pdf`, B = `PL-06_11-08-2025 (2).pdf`, * = incomplete. P stat in bar, P dyn in m. Equipment = found / on the drawing / proposed. PN « 10 + 16 » = both printed (worst values shown).

| Profil | L [m] | DE / PN | P stat max | P dyn min | Checks failed (DEMO) | Ventouses | Vidanges | Dup. |
|---|---|---|---|---|---|---|---|---|
| PL-06 (RSE 50m3 projeté → OSS 7) B | 596 | 160 / 10 + 16 | 2.0 | 2.7 | bélier (dépr.) | – / 0 / 0 | – / 0 / 0 | D1 |
| PL-06_AN-02 (OSS 7 → OSD 8) B | 1934 | 160 / 10 | 7.9 | 30.9 | – | 3 / 3 / 3 | – / 0 / 3 | D2 |
| PL-06_AN-03 (OSD 8 → BC) B | 937 | 110 / 10 | 4.4 | 27.6 | – | – / 0 / 2 | – / 0 / 2 | D3 |
| PL-06_AN-03' (BC → PQ91) B | 2635 | 110 / 10 | 5.9 | 2.6 | bélier (dépr.) | 2 / 2 / 4 | – / 0 / 2 | D4 |
| PL-06_AN-03-03 (P14 → N36) B | 1009 | 90 / 10 | 3.1 | 9.4 | – | 1 / 1 / 1 | – / 0 / 0 | D5 |
| PL-06_AN-04 (OSD 8 → N29) B | 4287 | 90 / 10 | 3.4 | −21.2 | P dyn, P service, bélier (dépr.) | 5 / 5 / 6 | – / 0 / 4 | D6 |
| PL-06_AN-04-01 (P21 → N47) B | 543 | 90 / 10 | 3.2 | 14.0 | – | – / 0 / 0 | – / 0 / 1 |  |
| PL-06_AN-04-02 (P22 → N46) B * | 180 | 90 / 10 | 3.6 | 31.2 | – | – / 0 / 0 | – / 0 / 0 |  |
| PL-06 (RSE 50m3 projeté → OSS 7) A | 596 | 160 / 10 | 2.0 | 2.7 | bélier (dépr.) | – / 0 / 0 | – / 0 / 0 | D1 |
| PL-06_AN-01 (OSS 7 → N25) A | 3805 | 90 / 10 + 16 | 9.1 | 21.2 | profondeur imprimée | 5 / 5 / 5 | – / 0 / 6 |  |
| PL-06_AN-01-01 (OSD 7 → N24) A | 1193 | 90 / 10 | 7.3 | 31.1 | – | – / 0 / 0 | – / 0 / 1 |  |
| PL-06_AN-02 (OSS 7 → OSS 8) A | 1524 | 160 / 10 | 7.9 | 31.1 | – | 1 / 1 / 2 | – / 0 / 2 | D2 |
| PL-06_AN-03 (OSS 8 → BC) A | 1340 | 110 / 10 | 3.6 | 17.9 | – | 3 / 3 / 3 | – / 0 / 2 | D3 |
| PL-06_AN-03 (BC → OSD 8) A | 2635 | 110 / 10 | 5.9 | 2.6 | bélier (dépr.) | 2 / 2 / 4 | – / 0 / 2 | D4 |
| PL-06_AN-03-01 (P12 → N34) A | 1398 | 90 / 10 | 3.1 | −15.8 | P dyn, P service, bélier (dépr.) | – / 0 / 0 | – / 0 / 0 |  |
| PL-06_AN-03-02 (P13 → N35) A | 625 | 90 / 10 | 3.6 | 20.0 | profondeur imprimée | – / 0 / 1 | – / 0 / 1 |  |
| PL-06_AN-03-03 (P14 → N36) A | 809 | 90 / 10 | 3.2 | 9.4 | – | 1 / 1 / 1 | – / 0 / 1 | D5 |
| PL-06_AN-03-04 (OSD 8 → N37) A | 1509 | 90 / 10 | 3.6 | −4.5 | P dyn, P service, bélier (dépr.) | 1 / 1 / 1 | – / 0 / 2 |  |
| PL-06_AN-03-05 (OSD 8 → OSD 9) A | 1897 | 110 / 10 | 3.3 | −3.7 | P dyn, P service, bélier (dépr.) | 4 / 4 / 4 | – / 0 / 3 |  |
| PL-06_AN-03-05-01 (OSD 9 → N38) A | 1033 | 90 / 10 | 3.3 | 11.6 | – | 1 / 2 / 2 | – / 0 / 2 |  |
| PL-06_AN-03-05-02 (OSD 9 → N39) A | 1427 | 90 / 10 | 5.3 | 31.2 | – | 3 / 3 / 4 | – / 0 / 2 |  |
| PL-06_AN-04 (OSS 8 → N29) A * | 1245 | 90 / 10 | 3.1 | 2.0 | P dyn, P service, bélier (dépr.) | – / 0 / 1 | – / 0 / 1 | D6 |
| PL-07 (OSD-6 → OSS-12) | 5940 | 160 / 16 | 8.7 | 11.4 | bélier (dépr.) | 5 / 5 / 8 | 4 / 4 / 7 |  |
| PL-07_AN-01 (OSS-10 → N26) | 3689 | 90 / 10 + 16 | 3.1 | −52.5 | P dyn, P service, bélier (dépr.) | 6 / 6 / 6 | – / 0 / 4 |  |
| PL-07_AN-04 (P18' → N40') | 530 | 90 / 16 | 4.9 | 31.2 | – | – / 0 / 0 | – / 0 / 1 |  |
| PL-07_AN-04 (OSS-14 → N40) * | 667 | 90 / 10 | 3.1 | −14.6 | P dyn, P service, bélier (dépr.) | – / 0 / 0 | – / 0 / 0 |  |
| PL-08 (BC2 → N46) | 1755 | 90 / 10 | 8.5 | 2.6 | bélier (dépr.) | 1 / 1 / 2 | – / 0 / 2 |  |
| PL-08_bis (P21 → N43) | 616 | 90 / 10 | 5.4 | 23.7 | – | 2 / 2 / 2 | – / 0 / 0 |  |
| PL-08_AN-01 (OSS-16 → N44) | 534 | 90 / 10 | 3.1 | −3.5 | P dyn, P service, bélier (dépr.) | – / 0 / 1 | – / 0 / 0 |  |
| PL-08_AN-01-01 (P20 → N45) | 541 | 90 / 10 | 5.2 | 30.0 | – | 2 / 2 / 3 | – / 0 / 0 |  |

**Synthesis**: 30 calculated, 0 calculation error. 14 pass every check with the DEMO values. Failed: water hammer low pressure 14 profiles, dynamic pressure 8 and service pressure 8 (the same 8), printed depth 2. No profile exceeds its PN in static. With the surge, 2 pipes pass above their PN (PL-06_AN-01 115 %, PL-08 101 %): accepted only by the DEMO k = 1.25. **Equipment**: 48 of the 49 real ventouses are found, 66 proposed. Vidanges are drawn on PL-07 only: 4 of 4 found there, but 51 proposed in total.

How to read the greens (they can be too optimistic):
- Velocity is always OK because the DEMO flow is *defined* by a velocity of 0.6 m/s (all pipes except PL-07).
- DEMO H0 = ground + 30 m at the start of a branch, + 1.5 m at a tank. It does not follow the network. On 6 pipes (PL-06_AN-01, AN-01-01, AN-02 A and B, PL-07_AN-04 from OSS-14, PL-08_AN-01-01) it is even above the DEMO water level of the tank upstream (network order read from the names, to confirm). On others it is too low: PL-06_AN-03 shows 3.6 bar static, about 6.8 bar if the RSE feeds it directly (still below PN 10).
- **The 8 red pipes climb.** PL-07_AN-01 and PL-07_AN-04 (OSS-14) have a point about 15 m **above** the DEMO 452 m: with this H0, PL-07 cannot feed them by gravity.

## 5. State of the PDFs
| PDF | State |
|---|---|
| `PL-07_11-08-2025_1` | 235 points read. Point 125: the printed PK is 100 m too small (typing error), corrected. Point 135 is absent from the drawing |
| `PL-07_11-08-2025_2` | 3 pipes. PL-07_AN-04 (OSS-14 → N40): 2 sheets of 3. The name PL-07_AN-04 is used for two different pipes |
| `PL-06_1` (A) | 14 pipes. PL-06_AN-04: 4 sheets of 20. 1 PK corrected, 2 depths that do not agree with the levels |
| `PL-06_11-08-2025 (2)` (B) | 8 pipes. PL-06_AN-04-02: second sheet without values. 5 of the 6 duplicates have the same ground survey as A, 1 has another route |
| `PL-08` | 4 pipes. 2 PK corrected |
| `PL-07_1` | **Scan without text: not read** (OCR or the original file is needed) |

Some pipe levels are not printed: 32 were deduced from ground − depth. Each correction or deduction is written on its row.

## 6. Final review: defects corrected
1. **Two PN printed on one pipe** (3 pipes): the smallest PN was used for everything and called « safe ». It is safe for the PN check only: the thicker PN 16 wall has a smaller bore, so more head loss and more surge. A second calculation (« enveloppe ») is now added. Before → after: PL-06_AN-01 surge 10.75 → 11.51 bar, P dyn min 22.4 → 21.2 m; PL-07_AN-01 P dyn min −47.7 → −52.5 m; PL-06 (B) closure time 7.2 → 8.4 s. No verdict changes today; with real values one could.
2. **Incomplete pipe announced as « Toutes les vérifications sont satisfaites »** (PL-06_AN-04-02): the sentence now says « sur la partie lue seulement (profil INCOMPLET) ». PL-07 results are unchanged.

## 7. Limits
- Not calculated: transient simulation, several levels or a demand profile upstream, flow taken along the pipe, fittings one by one, a change of DE or PN along the pipe.
- DXF: `import-dxf` was never tried on a real Covadis file. The DXF drawings were checked by software only, never opened in AutoCAD.
- PE100 wall thicknesses and tolerances were typed from memory: check them against EN 12201-2 and the supplier catalogue. PN is given at 20 °C: no reduction for warmer water is applied.
- Pressure is measured above the pipe axis, not above the ground (about 1.1 m less). The surge is applied to the whole pipe, even beside a tank: this is severe. Prices are invented. Where the low pressure check fails, the max pressure is no longer an upper bound.

## 8. Questions for the owner, most important first
1. **H0 and Q of each pipe** (note de calcul or synoptique), and the length and pipe between BC2 and OSD-6. Is there a real note de calcul to compare with?
2. **How are PL-07_AN-01 and PL-07_AN-04 fed?** Pumping, another tank, or flow opposite to the PK? Same question for the 6 other red pipes.
3. **Which PL-06 version is valid**, A or B? Can we have the missing sheets and a readable PL-07_1?
4. **Real closure times of the valves**, and the protections planned (ventouses, anti-bélier).
5. **PN**: where does it change on PL-06_AN-01 and PL-07_AN-01? Is the « PN 16 (PL-02) » printed on PL-06 (B) another pipe in the same trench? Why PN 16 on PL-07?
6. **Engineer, to confirm**: k = 1.25, 2 m cavitation margin, PE modulus 1.1 GPa, water temperature, 10 m service pressure (above the axis or the ground), 2 m at the arrival in a BC, 5 % singular losses, velocities.
7. Why are there no vidanges on the branches? Are the thresholds 0.5 m / 150 m / 300 m acceptable? « Altitude projet » = axis or invert of the pipe? Where is the rock? Real prices? Can we correct the positions of ref_05? Can we have one real Covadis DXF, with its coordinate system?

## 9. How to run (PowerShell, in the project folder)
```
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m hydra_etudes import-pl data/real/pl_pdf/
.venv\Scripts\python.exe -m hydra_etudes reseau data/real/profiles/PL-07_11-08-2025_1.csv
.venv\Scripts\python.exe -m hydra_etudes reseau-batch data/real/profiles/
.venv\Scripts\python.exe -m hydra_etudes studio
```
Results: `outputs/reseau-<name>/` and `outputs/reseau-synthese.xlsx`. Put the real H0, Q, PN and closure times in `config/network_scenarios.yaml`, section `profiles`, with `origin: owner`, then run the batch again. The private data and the results stay on this computer.
