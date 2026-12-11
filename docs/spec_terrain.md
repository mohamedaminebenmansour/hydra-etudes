# spec_terrain — site events (aléas de chantier)

Prototype, NOT for construction. Package `src/hydra_etudes/terrain/`, config `config/terrain.yaml`.

## 1. Purpose
On site the plan often cannot be followed: an owner refuses access, a building or an existing
network (STEG, ONAS, Tunisie Télécom) is on the route, rock, groundwater, a road or an oued to
cross, levels differ from the long profile, an existing ouvrage differs from the file. Hydra keeps
a register of these events, recalculates what each change does, and lists the documents and the
people needed. It never chooses the solution: every event stays « à valider par l'ingénieur ».

## 2. Register (model.py)
`registre.yaml` (or an Excel sheet « Evenements », same column names; `coudes` as « 45x2; 90x1 »,
`profil` as « pk:z; pk:z »): `projet`, `marche_ht`, `evenements[]` with `id`, `type`
(terrain.yaml types), `description`, optional `date`, `pk_debut/fin`, `solution`, `statut`,
`conduite {materiau, dn_mm (DE for PE), pn_bar}`, `Q_l_s`, `L_projet_m`, `L_variante_m`, `coudes`,
`P_aval_m`, `couverture_m`, `profil`, `prix_ml_ht`, `article`, `jours_arret`, `decision`, `par`.
A missing value only removes the check that needs it and is listed (« donnée manquante »).

## 3. Calculations (calcul.py), steps `TER.<event>.*`
T4.1 dL = L_var − L_proj; V = 4Q/(πD²) (D internal, hydraulics.yaml materials); f Swamee-Jain;
J = f/D·V²/2g; dH_lin = J·dL. T4.2 bends N·n·fT·V²/2g (Crane, equipement.yaml). T4.3 P' = P_aval − dH
≥ P_min (project_criteria). T4.4 cover ≥ depth_min (profile_rules). T4.5 new high / low points of
the variant profile → air valve / drain (avis). T7.1 thrust F = 2pA·sin(θ/2) at PN (Fascicule 71).
T12.1 dM = dL·PU; T12.2 stopped days; T12.3 register: ΣdM / marché HT ≤ avenant threshold
(paiement.yaml), Σ days. Only the checks of the event type (`verifier`) are made.

## 4. Outputs (sortie.py)
`registre_terrain.xlsx` (Evenements, Vérifications, Guide), `avis_terrain.md`,
`guide_aleas_chantier.md` (causes, solutions used in practice, documents, who, for every type),
`note_de_calcul.docx` + `note.json` (T4 → ch. 4, T7 → 7, T12 → 12; register table in ch. 1),
`trace.json`. Project ouvrage kind `terrain` (input registre .yaml / .xlsx).

## 5. CLI
`python -m hydra_etudes terrain modele|guide|calculer registre.yaml [-o dossier]`.

## 6. Sources
Tunisian land rules (expropriation loi 76-85 and loi 2003-26, occupation temporaire décret 1888,
crop indemnities by the CRDA: PISEAU II resettlement framework), décret 2014-1039 (ordres de
service, avenants), Fascicule 71 (trench, thrust blocks, as-built plan), National Academies
« Minimizing Utility Issues During Construction » (2024). To confirm for each marché.
