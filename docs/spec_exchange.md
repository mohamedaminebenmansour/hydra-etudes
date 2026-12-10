# spec_exchange — import and export of bureau d'études files (plan phase 5)

Plan « Hydra – from 3D demo to a bureau d'études workflow » (2026-12-10), phase 5. An import never
calculates: it only puts values (origin `imported`, source = file and row) and files into the
project. An export only formats what the project and its runs hold. Words, columns, missions:
config/exchange.yaml.

## 1. Adapters (src/hydra_etudes/echange/, registry `@register`, interface `Adapter.read / write`)

| key | import | export |
|-----|--------|--------|
| `valeurs_xlsx` | rows whose value or unit changed → `data.<bloc>.<clé>` / `<ouvrage>.<clé>` (unchanged rows are not read: a round trip changes nothing) | every value with unit, origin, source + empty besoins rows to fill |
| `prix_xlsx` | BPU rows → `data.prix.<code>` (unit « TND/<u> ») | BPU template prefilled with the DEMO prices of costs.yaml |
| `points_topo` | CSV / TXT N, X, Y, Z [, code], any separator, header or not, decimal comma → inputs/topo/<file> + `data.topo.<file>_nb_points, z_min, z_max, emprise_x, emprise_y` | CSV, DXF (POINT + label), GeoJSON WGS 84 when the project has an EPSG |
| `reseau` | .inp, .geojson, .shp or .zip of a shapefile, .kml / .kmz, .gpkg, .dxf (M13 readers) → new ouvrage `reseau_carte` with reseau.json | the network of a `reseau_carte` ouvrage in inp, geojson, kml, gpkg, dxf, shp |

Every error names the file and the line. Zip entries with `..` or an absolute path are refused.

## 2. Cartouche (echange/cartouche.py)

A framed title block (maître d'ouvrage, projet, ouvrage, mission, pièce, date, indice, PROTOTYPE
notice) under the drawing, right-aligned, sized from the drawing extents. Written on a copy only.

## 3. Dossier of a mission (echange/dossier.py)

`dossier-<project>-<mission>.zip` in outputs/_dossier/:
- 00_bordereau_d_envoi.xlsx: N°, pièce, ouvrage, fichier, nature, mission, date;
- 00_projet/: <project>.hydra, valeurs-<project>.xlsx, bpu-<project>.xlsx (APD, EXE);
- NN_<ouvrage>/: the output files of the ouvrage's last run kept for the mission (APS: notes,
  tables, figures; APD: + DXF, IFC, INP; EXE: + CSV, GeoJSON); DXF copies with the cartouche.

## 4. Entry points

- CLI: `projet lire <id> <type> <fichier>`, `projet ecrire <id> <type> [--ouvrage] [--formats]
  [--out]`, `projet dossier <id> [--mission] [--out]`.
- API: GET /api/echange; POST /api/projets/{pid}/importer/{key}?nom= (body = file);
  POST /api/projets/{pid}/exporter/{key}?ouvrage=&formats=; POST /api/projets/{pid}/dossier?mission=.
- Studio: step Données « Importer un fichier » (+ Excel templates); step Dossier « Dossier de la
  mission » and « Exporter des fichiers ».

## 5. Not yet

Imported prices are stored but not yet used by the cost calculations (they use costs.yaml);
survey points are not yet turned into a profile or a terrain model.
