# spec_studio_reseau: Studio views for the network module (adds to spec_studio.md)

New pipeline section in the left stepper: **Réseau** with views *Profil en long*, *Hydraulique adduction*, *Équipements*, *Coup de bélier*, *Carte*, *Livrables réseau*. Same rules as spec_studio (real data only, every number clickable → inspector, French, PROTOTYPE watermark, reduced-motion).

## 1. Profil en long (the signature view)
- Long horizontal chart, PK on x (zoom/pan, mini-map of the whole 5,940 m on top), z on y with vertical exaggeration ×10 (like 1/1000 × 1/100).
- Layers: terrain TN (brown), pipe (blue, thickness by DE), **static line** (dashed grey), **HGL** (blue line), PN limit line (red dashed = Hs − PN), pressure band coloured between pipe and HGL (green OK / orange low / red sub-atmospheric).
- Bottom bands exactly like the real drawing: points, TN, projet, partial and cumulative distances, depth, slope blocks RAMPE/PENTE with L and P.
- Equipment symbols with the PL-07 legend; **toggle "Réel vs Proposé"**: real ventouses/vidanges (from ref_05) vs engine proposals, with matched pairs linked and unmatched ones highlighted.
- **Animation "mise en eau":** water front advancing along the pipe from upstream, then HGL appearing; and a slider **Q (L/s)** and **H0 (m NGT)** that recompute live (client-side formulas mirrored from the engine results grid precomputed by the API for a range of Q to stay exact).
- Click a point → panel: TN, projet, depth, slope, P_stat, P_dyn, checks, CalcSteps.

## 2. Hydraulique adduction
KPI cards: Q, V, J (m/km), ΔH total, P_stat max (where), P_dyn min (where), PN used, EPANET cross-check %. Pressure along PK chart (static and dynamic) with PN limit; table per point.

## 3. Équipements
Table of proposals (PK, type, reason, z) and real ones, recall %, map of matches on the profile; "Accepter / Rejeter" buttons stored in the session (export to Excel) so the engineer can finalise.

## 4. Coup de bélier
Celerity, Joukowsky and Michaud values, envelope lines (P_stat + ΔH, P_dyn − ΔH) drawn on the profile, check vs PN; slider closure time T.

## 5. Carte
Leaflet + OpenStreetMap tiles (free). If the project has coordinates (DXF import with EPSG:22332 / 22391 → reprojected to WGS84 with pyproj), draw the route coloured by pressure with equipment markers. Without coordinates: show the project area (Oueslatia, Kairouan) with a note "coordonnées à importer (DWG Covadis → DXF)".

## 6. Livrables réseau
Download + preview: DXF profil en long (SVG preview of sheet 1 and sheet list 01-20), Excel tables, EPANET .inp, note chapter.
