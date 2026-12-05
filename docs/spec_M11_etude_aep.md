# spec_M11: "Étude AEP de A à Z" (new rural drinking-water project, like a bureau d'études APD)

Goal: from a project description (source, population, reservoir, network layout) produce the full APD study a Tunisian bureau d'études delivers to the CRDA, with every number traced, and **prove it by reproducing the real Chaâmba study** (data/real/chaamba/, ref_07).

## 1. Project input (`project.yaml`, format of data/real/chaamba/project.yaml)
Project, source (borehole levels, yield), population per group (+ growth), livestock, dotations per year, reservoir (levels, volumes), pumping constraints (start hour, STEG peak 19–23 h), network (pipes.csv, nodes.csv), design rules (J max m/km, standpipe flow, peak coefficients, PN rule), optional coordinates (nodes_xy.csv).
Inconsistencies in source documents are stored as `INCONSISTENT` notes and shown in the report, never fixed silently.

## 2. Modules (each value = CalcStep)
1. **Demand**: population projection; domestic + livestock (capped % config) + losses; peak day; annual consumption; monthly distribution (%) → daily per month (annual × pct / days); pumping hours per month = daily / (Q × 3.6).
2. **Reservoir behaviour**: hourly simulation over 24 h with the hourly consumption distribution, pumping schedule (windows from config: start hour, STEG peak avoidance, stop when full), capacity, initial volume; outputs table hour / % / consumption / pumping / volume + chart; checks: never empty, min volume, time full. Also auto-schedule mode: engine proposes the pumping windows (compare with the study's).
3. **Pumping**: static lift (dynamic level → wellhead; wellhead → reservoir inlet), losses of rising main (DW/HW), HMT, power = ρ g Q HMT / η (η config), hours/day; checks vs borehole yield.
4. **Network** (tree or looped):
   - Own solver for trees (exact flow from demands) + **WNTR/EPANET** for any network (cross-check).
   - Hazen-Williams with configurable exponent: 1.852 (default, EPANET) and **1.85** (legacy Tunisian software; used to reproduce Chaâmba). Report both.
   - Cases: dynamic (standpipes at 0.5 L/s simultaneously, peak coef 1) and static (coef 0.01 → reservoir level everywhere).
   - Checks: J ≤ J max (config 10 m/km) → flag "HI" like the study; velocity limits; min dynamic pressure at standpipes; **PN choice per pipe from static pressure** (> 100 m → PN16).
   - Internal diameter ↔ DE/PN catalogue (config/pipes.yaml) and the legacy mapping for Chaâmba {90:110, 74:90, 64:75, 51:63}.
5. **Water hammer (rising main)**: Joukowsky / Michaud envelopes, need for protection (air vessel) by criterion in config; compare with the study's envelopes (water_hammer_envelopes.csv). Optional v2: TSNet transient simulation.
6. **Quantities**: lengths per DE/PN (+5 % config), appurtenances (standpipes, air valves, drains, valves), trench volumes; DEMO prices TND.
7. **Comparison with the real study** (`m11_etude_aep/compare.py`): every reproduced table side by side: ours / study / difference / status.

## 3. Outputs (French, like the real APD annexes)
- Note APD: chapters Données de base, Besoins, Ressource, Réservoir (comportement), Pompage, Réseau (calcul hydraulique statique/dynamique), Coup de bélier, Quantités, Récapitulatif des vérifications, **Comparaison avec l'étude de référence** (for validation cases).
- Excel annexes in the same layout as the study: "Calcul hydraulique" (COND / DU / AU / LONG / DIAM / HWC / DEBIT / VITESSE / PERTE DE CHARGE; NOEUD / DEBIT / COTE / HGL / PRESSION), "Comportement du réservoir" (4 cases), "Consommation mensuelle".
- EPANET .inp of the network (reservoir + junctions + pipes, HW).
- Schematic synoptic DXF (nodes, pipes with DE/PN/length, reservoir, borehole, standpipes).

## 4. Map (Studio)
- **Schematic view (always available):** automatic layout of the tree/graph (pipe lengths respected as far as possible), nodes coloured by pressure, pipes by DE and velocity, labels; reservoir and standpipes icons; static/dynamic toggle.
- **Real map (when coordinates exist):** Leaflet + OpenStreetMap (and optional satellite layer for viewing). Nodes from `nodes_xy.csv` (lat, lon) or a georeferenced DXF.
- **"Placer les nœuds" tool:** the user clicks on the map to place each node (from the study's plan or from knowledge of the site) → saves nodes_xy.csv. Then optional check: ground elevation of each placed node from a free DEM (Copernicus GLO-30 via OpenTopography API key, or SRTM) vs the study's elevation → flags misplaced nodes (> 10 m difference).
- Area marker for projects without coordinates (e.g. Chaâmba: secteur Zouarine, délégation Dahmani, Le Kef) with a clear "position approximative" label.

## 5. Tests
ref_07 must be green (exact items) and approx items reported with explanation. Every module also has hand-calculated unit tests.
