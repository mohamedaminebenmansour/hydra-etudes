# spec_equipement — Equipment of the ouvrages (valves, flanges, collars, fittings)

Prototype, NOT for construction. Package `src/hydra_etudes/equipement/`, config `config/equipement.yaml`.

## 1. Rule: only the project's own pieces
The pieces (kind, DN, length, count, price) come only from the project's documents (bordereau des
prix, devis, demandes de prix). Hydra adds no piece. A value the calculation needs and the
documents do not give (flow, water depth, PN, overflow head …) is never assumed: the step is not
made and a **question for the owner** says what is missing and why.

## 2. Data (model.py)
`Nomenclature` → `Ouvrage` (one series of the bordereau: réservoir, brise-charge, chambre des
vannes, station, réseau) → `Ligne` (arrivée, départ, trop-plein, vidange, by-pass, refoulement,
divers; or one network structure « clé en main »: ventouse, vidange, sectionnement, réducteur,
niche, with `nombre` = quantity of the article) → `Piece` (article number, kind, DN, DN2, DE,
length, angle, flanges, quantity, unit, PU, PT, PN, material). `Donnee` = value + unit + origin
(`bordereau`, `plan`, `owner`, `demo`) + source. Saved as an editable YAML (`hydra_equipement/1`).

## 3. Reading a bordereau (lecture.py)
Header found by « Désignation »; unit, quantity, PU, PT columns from the header words. Articles
by their number; « L'unité : … » rows complete the article above; a second priced row without
number is kept as « <n>+ » so the series sum is whole. Series titles give the ouvrage type
(equipement.yaml `ouvrages`), line headings give the role (`roles`), the designation gives the
kind (`kinds`, first clause first), DN (`DN 150`, `150/100`, `DE 160 … DN 150`), length `L = …`,
bend angle (`1/4`, `1/8`), flanges (« à une bride » wins). Composite network articles: the list
in brackets (`2*DN 200 et 1*DN 80` split by DN). Flow limiter « 4 l/s » = Q of its line (origin
bordereau); reducer pressures « entrée 9 bars, sortie 4 bars » are read. Series « pose » without
« fourniture » are priced but not counted twice.

**Reading check**: sum of all priced articles of each series = printed series total (both real
bordereaux: every series equal).

## 4. Calculations (calcul.py), steps `EQP.<série>.<ligne>.*`
| Section | What | Formula / reference |
|---|---|---|
| E4.1 | DN continuity of a line (cones, tees, cone sold with a piece) | groups ≤ 1 |
| E4.2 | velocity at every DN of a pressure line | V = 4Q/(πD²) ≤ Vmax (hydraulics.yaml, shared criteria) |
| E4.3 | singular losses of standard pieces; friction of manchettes and colonnes | K = n·fT (Crane TP-410); Darcy + Swamee-Jain |
| E4.4 | overflow head needed to pass the inflow | max(orifice, Francis weir), durability.yaml; check vs available head if given |
| E4.5 | drain time | Torricelli, durability.yaml; ≤ hydraulics.yaml drain_hours |
| E4.6 | pressure reducers | ratio, P_out ≥ service_min (project_criteria), P_in ≤ PN |
| E7.1 | thrust on bends, tees, blind flanges, cones | F = 2pA sin(θ/2), pA, p(A1−A2); p = PN (or test pressure) |
| E12.1 | flanged joints, gaskets, bolts | J = ⌈brides/2⌉ × N; bolts EN 1092-2 per PN and DN |
| E12.2 | prices | q × PU = PT per article; series sum = printed total; equipment amount |

Supplier pieces (float valve, meter, flow limiter, reducer, strainer, check valve, filter, cone)
have no assumed K: listed as « fiche technique à obtenir ».

## 5. Outputs (sortie.py, service.py)
`note_de_calcul.docx` + `note.json` (12-chapter note: E4 → ch. 4, E7 → ch. 7, E12 → ch. 12;
questions table in ch. 2, avis table in ch. 11), `equipements.xlsx` (Nomenclature, Pièces lues,
Assemblages, Vérifications, Questions, Avis ingénieur), `questions_proprietaire.md`,
`avis_ingenieur.md`, `validations_modele.yaml`, `resultats.json`, `trace.json`, `scene.json` +
`scene.glb`. `service.etude()` does read → calculate → avis → files → 3D in one call (CLI and the
project runner, ouvrage kind `equipement`: input = bordereau .xlsx or nomenclature .yaml, plus an
optional `validations*.yaml`).

## 6. Engineer's avis (avis.py) — Hydra corrects nothing
A failed check, or an unpaired flange (info step), becomes an `Avis`: constat (values), pratique
usuelle and explications possibles (config `equipement.yaml avis.regles`, some acceptable on site:
existing piece re-used, cone supplied with the device…). Status `a_valider` until the engineer
writes a decision in `validations.yaml` (`<step id>: {decision: accepte|a_corriger|a_verifier,
motif, par, date}`); `accepte` needs a reason; an unknown word is refused; a decision whose step id
no longer exists is reported and ignored. The check stays failed in the trace: an accepted avis is
shown « accepté par … » with its reason, never turned into a pass.

## 7. 3D schematic (scene3d/equipement.py)
Sizes are steps `EQP.<o>.<l>.G<i>` (section E12.3, drawing only): gate valve face-to-face EN 558
series 14, flange D EN 1092-2, written length of manchettes / pipes, else k × DN (DEMO,
`equipement.yaml dessin`). Pieces follow the bordereau order along x, lines side by side, one layer
per line role (arrivée, départ, trop-plein, vidange…); valves with spindle and handwheel, flanges as
rings. Click: article, designation, quantity, PU / PT, velocity at its DN, singular loss, thrust,
joints / bolts of the line, avis of the line. Positions are schematic (cartouche says so) until a
plan layout is entered.

## 8. CLI
`python -m hydra_etudes equipement lire Bordereau.xlsx [-o n.yaml]` then edit the YAML (add
`donnees`), `python -m hydra_etudes equipement calculer n.yaml|Bordereau.xlsx [-o dossier]
[--validations v.yaml]`.

## 9. Not yet
Layout from the real plans (levels, axes: Guattar chamber, Zaghdoud BC / OC plans) instead of the
schematic order; link to the M10 profile equipment; DN 60/65 bolts (edition of EN 1092-2 to confirm).
