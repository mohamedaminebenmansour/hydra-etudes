# How AEP (drinking water) studies are made and validated in Tunisia

*Hydra research note, 4 Dec 2026. Sources: public JICA/DGGREE rural AEP studies (44 projects, programme 2001), AfDB rural AEP programme, real documents of the Zaghdoud project (PL-07 profile, pipe acceptance report). Criteria from the 2001 programme are a starting point: **confirm current values with the CRDA / DGGREE / SONEDE before any real use.***

## 1. Who does what

| Role | Rural AEP (example: Zaghdoud, Oueslatia) | Urban / communal |
|---|---|---|
| Owner (maître d'ouvrage) | **CRDA** of the governorate (here CRDA Kairouan), under the **DGGREE** (Ministry of Agriculture) | **SONEDE** |
| Operator after works | **GDA** (Groupement de Développement Agricole) | SONEDE |
| Design office | Bureau d'études (APS/APD/DCE) | Bureau d'études or SONEDE |
| Technical assistance / supervision | Assistance technique (here **AWMC Tunisia**) | SONEDE / maître d'œuvre |
| Contractor | Entreprise titulaire (here **Heni Barkia**) | Entreprise |
| Execution drawings | Contractor or **subcontractor (here SIGAT)** → "dossier d'exécution" | Contractor |
| Materials control | Manufacturer lab + client → **PV de réception** (here Bestoplast, EN 12201-2:2024) | same |

## 2. Life of a project (what is produced, who validates)

1. **Faisabilité / APS**: needs, resources, options, discussed with the CRDA (and SONEDE if connecting to its network).
2. **APD (avant-projet détaillé)**: basic data, technical design of each element (water point, pipes, reservoirs, pumping), descriptive report, confidential estimate, annexes (system diagram, **hydraulic calculation**, **reservoir behaviour**, pump curves…).
3. **DAO/DCE**: tender documents; contractor selected (e.g. "AO N°26/2023").
4. **Dossier d'exécution** (contractor/subcontractor): plan topographique, **profils en long** per pipe (like PL-07: planches 1/1000 × 1/100), ouvrages (OSS, OSD, BC, ventouses, vidanges), details. The cover page has stamp boxes **"Date d'arrivée / Assistance technique / Maître d'ouvrage"**: this is the visa circuit (assistance technique checks → maître d'ouvrage approves).
5. **Materials acceptance**: PV de réception per lot (dimensions, physical and mechanical tests), signed by client, CRDA, assistance technique and supplier.
6. **Works** → **pressure tests per section in presence of the administration** → réception provisoire → réception définitive.

## 3. Typical design criteria seen in Tunisian rural AEP studies (to confirm)
- Domestic dotation: 25 L/inhab/day grouped (+2.5 %/yr), 20 L/inhab/day dispersed; livestock 5 L/head/day (sheep, goats), 30 L/head/day (cattle, equines), livestock capped at 40 % of domestic.
- Losses 15 %; peak daily coefficient 1.25; peak hourly 1.8.
- Min pressure ≥ 10 m at the most unfavourable standpipe (borne fontaine); max static/dynamic ≤ PN of pipes (16 bar max).
- Pumping main velocity 0.4–1.2 m/s; Bresse D = 1.5 √Q; singular losses fixed ~3 m on pumping heads.
- Pumping avoiding the STEG peak period (19:00–23:00).
- PEHD pipes, PN10 / PN16 classes, DE 63–200 mm.
- **Air valves (ventouses) at high points; drains (vidanges) only at low points serving sufficiently long sections.**
- Laying depth 0.80–1.50 m; trench width 0.60 m (one pipe); sand bed only in rocky ground; **minimum slopes 0.3 % rising, 0.6 % falling**; setbacks 7.5 m from tracks, 15 m from roads.
- Water hammer checked with wave celerity ~400 m/s (PEHD).
- Pipe lengths +5 % in quantities.

## 4. Software used by Tunisian design offices and contractors
| Task | Software |
|---|---|
| Survey, terrain model, longitudinal profiles, drawings | **AutoCAD + Covadis** (also Civil 3D, Mensura) |
| Network hydraulics | **EPANET**, WaterCAD/WaterGEMS, LOOP (older studies) |
| Water hammer | HAMMER, or analytical (Joukowsky / Michaud) |
| GIS / maps | ArcGIS, QGIS, Global Mapper |
| Notes, quantities | Word, Excel |

Our engine replaces these with: CSV/DXF import (ezdxf), our own hydraulics + **EPANET engine via WNTR** for cross-check, analytical water hammer, DXF profile output (opens in AutoCAD/Covadis), Excel and Word.

## 5. Coordinates and levels in Tunisia
- Altitudes in **m NGT** (Nivellement Général de la Tunisie), as on PL-07.
- Plan coordinates usually Carthage / UTM 32N (EPSG:22332) or Carthage / Nord Tunisie (EPSG:22391); ask which one the survey uses.
- DWG files (Covadis) → convert to DXF with the free **ODA File Converter**, then our engine reads them.

## 6. What to ask the owner for (to make Zaghdoud a full real test)
1. The **hydraulic calculation note / APD** of Zaghdoud: design flow on this adduction, upstream piezometric level (BC2 / reservoir levels), standpipe/connection demands.
2. The **DWG files** of the profiles and the synoptic plan (with coordinates).
3. The other profiles (PL-01 … PL-xx) and the list of ouvrages (BC, Red.P, RSP, SR) with levels.
4. Pressure test reports of the laid sections (real measured values = great validation data).
