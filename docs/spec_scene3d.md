# spec_scene3d — 3D of every reservoir type (plan phase 6)

PROTOTYPE – NOT FOR CONSTRUCTION. Plan: https://claude.ai/artifact/5yLgVSKPS6gddyYgkZprTk

## 1. Rule
The scene is drawn from the calculation trace only. A builder reads the value or an input of a
step (`StepIndex.v(id)`, `.i(id, key)`) and places it; it never sizes anything. A position the
engine does not fix (column angles, pipe crossings, terrain extent, z = 0 reference) is a
drawing choice: it comes from `config/scene3d.yaml` `layout` and is written in the part note.
`Scene.missing_sources(trace ids)` must be empty (parts, values, quantities, gauges, dims).

## 2. Builders (registry, `config/scene3d.yaml` `builders`, first `detect` step found wins)
| Builder | Detect | Types | Read from |
|---|---|---|---|
| circular | `M2.EL.wall.A` | château (kind chateau_eau), chateau_fut, chateau_poteaux, sol_circulaire, semi_enterre | `M2.EL.<name>.A/.V/.z` (disc D, annulus r+b, shaft Ds+t, columns n+D, beams b×h, footings n+B, dome R_d+f_d), `M2.GEO.*`, `M2.GEO.COL.*`, `M3.HOOP.B<k>` bands, `M5.*/M6.* .As_prov` bars (n per m, phi), `.d` cover |
| rect | `M12.RECT.Vc` | rect_sol, rect_enterre, bache_reprise | `M12.RECT.Vc` (Lx, Ly, B, e, H, n, e_p, ov, t_r, t_c), `M12.RECT.V` (Hw), `a_long`, wall face bars, `CAT.ENT.z_top` (cover), `M12.RECT.h_gw`, `CAT.BR.D/c/h_dead` |
| brise_charge | `CAT.BC.CONC` | brise_charge | `CAT.BC.CONC` (a, e, e_r, e_d, H), `V_a` (Hw), `D`, `Q_o` (D_o) |

No scene (None) for pipes, networks, profiles and AEP studies.

## 3. Scene JSON (`m12_reservoir/scene/model.py`)
Shapes: box, cylinder, tube, beam, dome, bars, hoops, verticals, mesh, polyline. A part has
`sources` (sizing steps), `checks` (step prefixes, from config `checks`), `values` (callout
texts), `quantities` (BOQ: concrete from `M2.EL.*.V`, steel steps, or the drawn volume labelled
as such). The scene carries `callouts` (numbered, config `callouts`), `dims` (cotes),
`gauges` (config `gauges` + the smallest check margin), `cartouche` (identity of the note),
`inputs` (ouvrage values with origin) and `steps` (every step the viewer may show).

## 4. Files and API
Each project run of a tank writes `outputs/<ouvrage>/scene.json` and `scene.glb` (glTF 2.0,
Y up, one node per part, `extras` = id, group, sources); `run.json` `scene`. GET
`/api/projets/{pid}/ouvrages/{oid}/scene` (404 when none). `.glb` is in the plans and APD / EXE
dossier lists.

## 5. Studio « Plans et 3D »
Blueprint viewer (viz/tank3d.js): grid, cartouche, layers (béton, armatures, eau, équipements,
terrain, cotes, étiquettes), section plane, exploded view, numbered callouts; side: gauges,
callout list, and the panel of the clicked part (key values, drawn sizes, quantities, sizing
steps with formula, numbers, reference and a link to the note, checks, inputs with origin).
The model opens whole (no cut by default; soil of buried tanks is translucent `backfill`).
Card « Pièces »: one checkbox per part grouped by layer, « Masquer / Isoler cette pièce » on the
clicked part, « Tout afficher »; hidden parts are kept per ouvrage in localStorage
`hydra.3d.<projet>.<ouvrage>`. Uncalculated tanks are listed with « Calculer » buttons
(« Calculer les N »); the Calcul step has « Calculer tous les ouvrages ».

## 6. Tests (`tests/test_scene3d.py`)
Sizes equal the designed dimensions (château: raft z −2.0, D 9.45, top 24.3, wall r 3.0 / 3.2;
semi-buried raft top −1.5, groundwater −1.0; brise-charge a 1.2, Hw 1.0; rect hand trace:
walls, partition, cells, bars at the cover), no missing source, rebuild from trace.json equal,
GLB header and nodes, project run + API, click-through in `tests/ui/workflow_flow.cjs`.

## 7. Open
Slab bars of rect tanks (M12 gives As_req, no chosen bar); valve chamber and access of the
catalogue types (only the demo « Cuve rectangulaire 3D » has them); animations of levels for
the catalogue types (the bâche hourly balance is a candidate track); IFC for the new shapes.
