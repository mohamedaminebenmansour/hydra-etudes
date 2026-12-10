# hydra-etudes

> **PROTOTYPE – NOT FOR CONSTRUCTION.** Most coefficients and prices are DEMO values. Every result must be
> checked by a qualified engineer before any use.

Deterministic calculation engine (no AI in the calculations) for two kinds of studies:

- **Elevated water tank** (château d'eau) in reinforced concrete: needs, geometry, loads, structure, BAEL
  design, foundation, quantities, EPANET demo, drawings and calculation note.
- **Water supply pipe** (réseau, adduction) from its longitudinal profile: pressures, water hammer, slopes,
  ventouses and vidanges, quantities, "profil en long" drawing, Excel file, EPANET model and note.

Every value is traced: formula, inputs, unit and reference. Coefficients are in `config/*.yaml`.

New to all this? Read the step-by-step [beginner guide](docs/GUIDE_DEBUTANT.md).

## Install the simple way (Windows)

Double-click `windows\installer.bat`, then the **Hydra Studio** icon on the desktop. The first start
opens an example project with 6 reservoirs. Details: [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md).
On any system: `pip install -e .` then `hydra-studio`.

## Install (developer)

Python 3.11 or more, on Windows:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .[dev]
.venv\Scripts\activate
set PYTHONUTF8=1
pytest
```

(PowerShell: `$env:PYTHONUTF8 = "1"` instead of `set`.)

## Simple install (network drawn on the map)

1. Python 3.11 or more, then in the folder of the project: `pip install -e .`
2. Start the Studio: `python -m hydra_etudes studio`, then open the group « Réseau depuis la carte ».
3. No QGIS, no PostgreSQL / PostGIS, no GDAL: every file format (INP, KML, Shapefile, GeoPackage, DXF) is read in Python.
4. The map and every calculation work offline; map tiles and OpenTopography are asked only after a click.
5. Free AI assistant (optional): Ollama on this computer; without it, the integrated rules texts answer.

## Commands

| Command | What it does |
|---|---|
| `hydra-studio` (or `python -m hydra_etudes`) | Hydra Studio in the browser; first start creates an example project |
| `python -m hydra_etudes studio` | Hydra Studio in the browser, on this computer only |
| `python -m hydra_etudes demo` | study of the demo tank, files in `outputs/` |
| `python -m hydra_etudes validate` | engine against the reference cases of `tests/reference/` |
| `python -m hydra_etudes import-pl data/real/pl_pdf/` | "profil en long" PDFs -> profiles in `data/real/profiles/` |
| `python -m hydra_etudes import-dxf plan.dxf --epsg 22391` | plan DXF (Covadis) -> profiles with coordinates |
| `python -m hydra_etudes reseau <profile.csv>` | study of one pipe, files in `outputs/reseau-<name>/` |
| `python -m hydra_etudes reseau-batch data/real/profiles/` | every pipe, and one synthesis table |

`--help` after a command gives its options.

## Plan Covadis / AutoCAD (DWG -> DXF)

DWG is a closed format: convert the drawing to DXF first. In AutoCAD or Covadis: *Enregistrer sous*, type DXF
(2018 or older). Without AutoCAD, with the free **ODA File Converter** (Open Design Alliance,
<https://www.opendesign.com/guestfiles/oda_file_converter>); it works on this computer:

1. Put the DWG files in a folder, for example `data/real/dwg/`.
2. *Input folder* = this folder, *Output folder* = `data/real/dxf/`.
3. *Output version* = `2018 ASCII DXF`, *Input files filter* = `*.DWG`, tick *Audit*, then *Start*.
4. `python -m hydra_etudes import-dxf data/real/dxf/<plan>.dxf --epsg 22391`
5. `python -m hydra_etudes reseau-batch data/real/profiles/`, then open the Studio, view *Carte*.

What the drawing must hold, in the model space, for each pipe:

- the route in plan: 3D polyline, 2D polyline or lines end to end (without it, points with numbers);
- the **TN** and the **projet** level: two 3D polylines on the same route, or points, or blocks with attributes
  (number, TN, projet, depth, PK). Covadis objects must be exploded or exported as 3D polylines first.

The meaning of Z comes from the layer name (`TN`, `terrain`, `projet`) or from `--tn-layer` and `--projet-layer`.
A missing TN or projet is never invented: the message says what is missing. Several routes give several
profiles; `--layer` chooses. Names of layers and attributes: `config/network_dxf.yaml`.
DE, PN, Q and H0 of the pipe: `config/network_scenarios.yaml`, `profiles.<name>` (else DEMO values).

Coordinate system, to ask to the surveyor:

| `--epsg` | System | Use |
|---|---|---|
| 22391 | Carthage / Nord Tunisie (Lambert) | land, north of 34°39' N (Kairouan) |
| 22332 | Carthage / UTM 32N | E about 500 000, N about 4 000 000 m |
| 22392 | Carthage / Sud Tunisie (Lambert) | land, south of 34°39' N |
| 32632 | WGS 84 / UTM 32N | GPS surveys; read as 22332, the map is wrong by about 460 m |

The position on the map is right to about 14 m (accuracy of EPSG:1130, Carthage to WGS 84). Lengths and levels
are those of the drawing, not transformed.

The map draws the route without internet. The OpenStreetMap background is loaded only after a click: the area
shown is then sent to the OpenStreetMap server.

## AI assistant (free, optional)

The AI only reads input values in a text and writes explanation paragraphs; it never calculates. Every
number of a paragraph must be a value of the results (number guard), else the built-in text is used.
`provider` in `config/ai.yaml`:
- `rules`: nothing to install, works offline (also the automatic fallback, with a notice).
- `ollama` (shipped, local, private): install from ollama.com, then `ollama pull llama3` (model in
  `config/ai.yaml`; if it is missing, the first installed of `models_preference` is used, never a
  `*-coder` model, never a `:cloud` model unless listed in `cloud_models_allowed`).
- `gemini` (free tier, demo data only): key from aistudio.google.com, `setx GEMINI_API_KEY "..."`,
  restart VS Code.

## Private data

The repository is public. Client data stays on the computer and is never committed: `data/real/` (PDF, DWG, DXF,
profiles), `outputs/`, and the references made from them (see `.gitignore`). Without these files, the tests that
need them are skipped, and the Studio shows the synthetic profile of `data/demo/`.

## Documentation

`docs/PROGRESS.md` (state, decisions, next steps), `docs/spec_*.md` (specifications), `docs/REVIEW.md` and
`docs/AUDIT.md` (checks), `CLAUDE.md` (rules of the code).
