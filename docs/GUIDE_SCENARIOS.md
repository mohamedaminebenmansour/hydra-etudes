# Hydra Studio – guide pas à pas avec les scénarios / step-by-step guide with the scenarios

> **PROTOTYPE – PAS POUR LA CONSTRUCTION / NOT FOR CONSTRUCTION.** Les lieux sont de vraies
> délégations tunisiennes, mais **toutes les valeurs des scénarios sont inventées (DEMO)**, sauf
> l'étude Chaâmba (étude publique réelle). Tout résultat doit être vérifié par un ingénieur.
> Places are real Tunisian délégations, but **every scenario value is invented (DEMO)**, except
> Chaâmba (a real public study). Every result must be checked by an engineer.

[Français](#français) · [English](#english)

---

# Français

Ce guide est pour quelqu'un qui n'a **jamais** utilisé Hydra. Suivez les parties dans l'ordre.
Vous n'avez besoin d'aucune commande : tout se fait avec la souris.

## Partie 0 – Ce que contient le pack

Le fichier `hydra-pack-scenarios.zip`, une fois décompressé (clic droit → « Extraire tout… »),
donne un dossier `hydra-pack-scenarios` avec :

| Dossier ou fichier | À quoi il sert |
|---|---|
| `GUIDE_SCENARIOS.md` | ce guide |
| `SCENARIOS.md` | la liste des 16 scénarios : le contexte, ce que vous apprenez |
| `RESULTATS.md` | ce que chaque calcul doit donner (nombre de vérifications, celles en échec) |
| `1_projets/` | un fichier **.hydra** par scénario = un projet complet, prêt à ouvrir |
| `2_fichiers_a_importer/` | les fichiers « reçus » (profil en long, réseau EPANET, levé topo, BPU Excel…) pour apprendre à importer |
| `3_exercices/` | des fiches de valeurs à saisir **à la main**, et leurs solutions (.hydra) |
| `4_exemple_dossier/` | le dossier APD (zip) d'un projet complet, comme on le remet au maître d'ouvrage |

**Un fichier .hydra** = un projet enregistré (ses valeurs + ses fichiers d'entrée). Il se garde,
s'envoie par e-mail et se rouvre quand on veut. Les résultats ne sont pas dedans : on clique
« Calculer » et ils reviennent, identiques.

Les 16 scénarios :

| N° | Scénario | Niveau |
|---|---|---|
| 01 | Château d'eau 150 m3 sur fût – Regueb (Sidi Bouzid), étude complète | débutant |
| 02 | Bâche de reprise 2 cuves – Bou Salem (Jendouba) | débutant |
| 03 | Brise-charge – Zriba (Zaghouan) | débutant |
| 04 | Réservoir circulaire au sol 500 m3 – Korba (Nabeul) | débutant |
| 05 | Réservoir semi-enterré 50 m3 – Beni Khedache (Médenine) | débutant |
| 06 | Château d'eau 200 m3 sur fût de 22 m – Bargou (Siliana) | intermédiaire |
| 07 | Château d'eau 75 m3 sur 6 poteaux – Sbiba (Kasserine) | intermédiaire |
| 08 | Réservoir rectangulaire au sol 2 × 250 m3 – Agareb (Sfax) | intermédiaire |
| 09 | Réservoir rectangulaire enterré 1 000 m3, nappe haute – Raoued (Ariana) | avancé |
| 10 | Conduite de refoulement DE160 PN16, 2,6 km – El Ksar (Gafsa) | intermédiaire |
| 11 | Conduite gravitaire DE110 PN10, 1,8 km – Testour (Béja) | débutant |
| 12 | Réseau d'un douar importé d'EPANET – Haffouz (Kairouan) | intermédiaire |
| 13 | Étude AEP Chaâmba (étude réelle JICA / DGGREE) | intermédiaire |
| 14 | Projet AEP complet Ouled Ayar (Siliana) : bâche, refoulement, château, réseau, levé, BPU | avancé |
| 15 | Nouveau réservoir : choix du type et variantes – El Fahs (Zaghouan) | avancé |
| 16 | Profil en long saisi dans Excel – Mateur (Bizerte) | intermédiaire |

Les 8 types de réservoirs du catalogue sont tous couverts (scénarios 02 à 09).

## Partie 1 – Installer Hydra (une seule fois)

Le détail est dans `docs/INSTALL_WINDOWS.md` du dossier Hydra. En bref :

1. Installer **Python 3.11 ou plus** depuis <https://www.python.org/downloads/>. Sur le premier
   écran, **cocher « Add python.exe to PATH »**, puis « Install Now ».
2. Ouvrir le dossier Hydra (par exemple `C:\Users\Lenovo\Desktop\hydra\hydra-etudes`), puis son
   dossier `windows`.
3. Double-cliquer **`installer.bat`**. Attendre « Installation terminee », appuyer sur une touche.
   Une icône **Hydra Studio** apparaît sur le bureau.

Si Windows affiche « Windows a protégé votre ordinateur » : « Informations complémentaires » →
« Exécuter quand même ».

## Partie 2 – Ouvrir Hydra Studio (chaque jour)

1. Double-cliquer **Hydra Studio** sur le bureau (ou `windows\hydra-studio.bat`).
2. Une fenêtre noire s'ouvre : **la laisser ouverte** tant que vous travaillez. Le navigateur
   s'ouvre tout seul sur Hydra Studio (adresse `http://127.0.0.1:8000`).
3. Pour arrêter Hydra : fermer la fenêtre noire.

À gauche, le **menu** : « Projets » en haut, puis les 8 étapes du projet ouvert :
**Projet → Données → Besoins → Ouvrages → Calcul → Note de calcul → Plans et 3D → Dossier**.
Chaque étape a une pastille : verte = prête, orange = à voir, rouge = vérification en échec.

## Partie 3 – Mettre les scénarios dans Hydra

**Méthode A – tous d'un coup (conseillée).** Dans le dossier Hydra, dossier `windows`,
double-cliquer **`scenarios.bat`**. En quelques secondes, les 16 scénarios s'ajoutent à
« Mes projets ». Un scénario déjà présent n'est pas touché (vos modifications sont gardées).

**Méthode B – un par un.**
1. Dans Hydra Studio, cliquer **Projets** (en haut du menu).
2. Descendre à la carte **« Importer un projet .hydra »**, cliquer **« Choisir un fichier »**.
3. Choisir par exemple `1_projets\s03-brise-charge-zaghouan.hydra`. Le projet s'ouvre.

## Partie 4 – Premier tour complet avec le scénario 03 (brise-charge, 10 minutes)

1. **Projets** → ligne « Brise-charge sur adduction gravitaire – Zriba (Zaghouan) » → **Ouvrir**.
2. **Projet** : vous voyez le nom, le maître d'ouvrage (CRDA), la mission (APS), le gouvernorat,
   la délégation et le **profil de critères** (`dggree` = règles DGGREE). Rien à changer.
3. **Données** : chaque valeur a une **origine** :
   - « valeur DEMO – à confirmer avec le maître d'ouvrage » = inventée pour la formation ;
   - « valeur par défaut de la configuration » = valeur du logiciel, à confirmer ;
   - « valeur saisie » = tapée par vous ; « importé d'un fichier » = lue dans un fichier.
   Pour changer une valeur : cliquer dans la case, taper, appuyer sur **Entrée**.
4. **Ouvrages** : le brise-charge et son formulaire (débit, charge amont, cote du radier, temps de
   séjour, hauteur d'eau), avec l'unité de chaque champ.
5. **Calcul** : cliquer **Calculer**. En moins d'une seconde : « Étapes tracées 15 »,
   « Vérifications conformes 3 / 3 ». Vert = tout va bien.
6. **Note de calcul** : les 12 chapitres de la justification. Chaque ligne donne la formule, les
   valeurs, le résultat, la référence et le verdict. **« Télécharger la note (Word) »** donne le
   fichier .docx ; **« Créer le PDF »** marche si LibreOffice est installé.
7. **Plans et 3D** : les plans (DXF) et la maquette. Clic sur une pièce = toutes ses valeurs.
8. **Dossier** : choisir la mission puis **« Construire le dossier »** → un zip avec le bordereau
   d'envoi, le projet, les notes, les plans. **« Télécharger le projet seul (.hydra) »** = la
   sauvegarde du projet à garder ou à envoyer.

Bravo : vous avez fait le parcours complet d'une étude.

## Partie 5 – Exercices : saisir un projet à la main

Ouvrir `3_exercices\FICHES_EXERCICES.md` (avec le Bloc-notes, ou glisser le fichier dans le
navigateur). Pour l'**exercice 1** (réservoir semi-enterré 100 m3, Souk Lahad) :

1. **Projets** → carte **« Nouveau projet »** : taper le **Nom**, choisir le **Maître d'ouvrage**,
   la **Mission**, le **Profil de critères** de la fiche → **Créer**.
2. **Projet** : remplir **Gouvernorat**, **Délégation**, **Système de coordonnées (EPSG)**.
3. **Ouvrages** → carte **« Ajouter un ouvrage »** : Type = « Réservoir ou ouvrage (catalogue) »,
   **Réservoir ou ouvrage** = « Réservoir circulaire semi-enterré », **Nom** = celui de la fiche →
   **Ajouter**. Le formulaire apparaît, rempli avec les valeurs par défaut.
4. Taper chaque valeur de la fiche dans son champ (Entrée après chaque champ). Le badge passe à
   « valeur saisie ».
5. **Calcul** → **Calculer**. Comparer avec la ligne `e01-…` de `RESULTATS.md`.
6. Pour comparer avec la solution : **Projets** → **Importer un projet .hydra** →
   `3_exercices\solutions\e01-semi-enterre-kebili.hydra`.

**Exercice 2** (brise-charge, Nefza) : saisir, calculer, puis **changer le débit** (Ouvrages) et
revenir à **Calcul** : le message « Les données ont changé depuis ce calcul : à relancer »
apparaît. Recalculer. C'est ainsi que Hydra évite les notes de calcul périmées.

**Exercice 3** (château d'eau 300 m3, Ksibet el Médiouni) : saisir, calculer, ouvrir
**Plans et 3D**, puis **Dossier** → mission APD → **Construire le dossier**.

## Partie 6 – Importer des fichiers reçus

Les fichiers de `2_fichiers_a_importer\<scénario>\` imitent ce qu'un bureau d'études reçoit.

**a) Un réseau EPANET (.inp) – scénario 12.**
1. Créer un nouveau projet (Partie 5, étape 1), puis dans **Projet** mettre **EPSG = 22391**.
2. **Données** → carte **« Importer un fichier »** → **Type de fichier** = « Réseau (EPANET .inp,
   GeoJSON, …) » → **Fichier** = `reseau_douar_haffouz.inp` → **Nom du réseau** →
   **Importer**. Un ouvrage « réseau » est créé.
3. **Calcul** → **Calculer**. Vous verrez 14 vérifications en échec « DE / PN par défaut (valeur
   DEMO non confirmée) » : **un fichier .inp ne contient pas le DE ni le PN des tuyaux**, seulement
   le diamètre intérieur. C'est la leçon : il faut les saisir, ou importer un fichier SIG qui les
   contient (scénario 14, fichier GeoJSON : 0 échec de ce type).

**b) Un levé topographique (CSV) – scénario 14.** Type de fichier = « Points de levé
topographique » → `leve_site_chateau_ouled_ayar.csv` (séparateur `;`, virgule décimale, comme un
fichier de topographe). Hydra lit 169 points et écrit leur résumé dans **Données** (nombre, cotes
min / max, emprise).

**c) Le bordereau des prix (BPU, Excel) – scénario 14.** Type = « Bordereau des prix unitaires »
→ `bpu_marche_ouled_ayar.xlsx`. Pour faire le vôtre : dans **Données**, lien « bordereau des
prix (Excel) » = modèle à remplir.

**d) Des valeurs corrigées dans Excel – scénario 14.** Type = « Valeurs du projet (Excel) » →
`valeurs_corrigees_ouled_ayar.xlsx`. Seules les lignes modifiées sont lues (ici 2 valeurs : la
population et la contrainte du sol). Pour faire le vôtre : **Dossier** → « Valeurs du projet
(Excel) », modifier la colonne Valeur, réimporter.

**e) Un profil en long (CSV) – scénarios 10 et 11.** **Ouvrages** → « Ajouter un ouvrage » →
Type = « Conduite sur son profil en long (CSV) » → **Ajouter**. Dans la carte de l'ouvrage,
« Ajouter un fichier » : d'abord le `.csv`, puis le `.meta.json` (titre, DE, PN). Dans **Données**,
ajouter `<ouvrage>.Q_l_s` (débit, L/s) et `<ouvrage>.H0_m_ngt` (cote piézométrique de départ, m)
avec « Ajouter une valeur » ; sinon Hydra prend des valeurs DEMO et le dit.

**f) Un profil saisi dans Excel – scénario 16.** Type = « Profil en long à importer (PDF, DXF,
CSV, XLSX) », puis ajouter `PL1_mateur.xlsx` et `PL1_mateur.meta.json`. Hydra lit le tableau
(en-têtes français « Abscisses, Altitudes TN, Altitudes projet »), contrôle profondeurs et pentes.

## Partie 7 – Lire les résultats (et les échecs voulus)

Dans **Calcul**, « Vérifications conformes 122 / 123 » veut dire qu'une vérification est rouge.
Cliquer « 1 vérification(s) non satisfaite(s) » pour voir laquelle, puis la chercher dans la
**Note de calcul**. `RESULTATS.md` explique chaque échec en clair. Quelques échecs sont **voulus**
pour apprendre à corriger :

| Scénario | Échec | Comment corriger |
|---|---|---|
| 01 Regueb | hauteur du château 18 m < 21 m nécessaires pour la pression au point haut | Données → `chateau.tower_height_m` = 21 → recalculer |
| 09 Raoued | couverture sous 0,60 m de terre et soulèvement par la nappe à 3 m | épaissir la dalle, réduire la couverture, ou lester le radier (à étudier) |
| 11 Béja | dépression du coup de bélier à la fermeture instantanée (DEMO) | temps de fermeture plus long ou protection anti-bélier |
| 12 Haffouz | DE / PN absents du fichier .inp | saisir DE et PN, ou importer un SIG |
| 13 Chaâmba | écarts de l'étude réelle de 2001 (pointe STEG, pertes de charge…) | rien : c'est la comparaison avec l'étude |

## Partie 8 – Enregistrer et réutiliser ses projets

- **Tout est enregistré automatiquement** dans le dossier `projects` du dossier Hydra, un
  sous-dossier par projet. Fermer le navigateur ne perd rien.
- **Rouvrir** : Projets → Mes projets → **Ouvrir**.
- **Garder une copie / envoyer à un collègue** : **Dossier** → **« Télécharger le projet seul
  (.hydra) »**. Le collègue l'ouvre avec « Importer un projet .hydra ».
- **Partir d'un projet existant** : importer son .hydra (il reçoit un nouveau nom s'il existe déjà),
  puis changer les valeurs.
- **Sauvegarde** : copier de temps en temps le dossier `projects` sur une clé USB ou un disque.

## Partie 9 – Problèmes fréquents

| Ce que vous voyez | Que faire |
|---|---|
| Le navigateur dit « Impossible d'accéder au site » | la fenêtre noire est fermée : relancer Hydra Studio |
| « Python est introuvable » à l'installation | réinstaller Python en cochant « Add python.exe to PATH » |
| Un calcul reste « Calcul en cours… » longtemps | normal pour le scénario 15 (variantes, 2 à 4 minutes) et les cuves rectangulaires (environ 40 s) |
| « valeur proposée par l'IA : à valider » | Données → bouton **Valider** à côté de la valeur |
| Message rouge en français | il dit quelle valeur ou quel fichier pose problème : le corriger et recommencer |

## Partie 10 – Pour la suite (données réelles)

Les valeurs des scénarios sont dans `data/scenarios/scenarios.yaml` du dossier Hydra. Quand les
vraies données arrivent (plans, levés, BPU, études), on remplace les valeurs DEMO (origine
« donnée du maître d'ouvrage » ou « importé d'un fichier ») et on reconstruit le pack avec
`python -m hydra_etudes scenarios`.

---

# English

This guide is for someone who has **never** used Hydra. Follow the parts in order. No command is
needed: everything is done with the mouse. The Studio screens are in French; the French words
you click are written **in bold** as they appear on screen.

## Part 0 – What the pack holds

Unzip `hydra-pack-scenarios.zip` (right-click → « Extract all… »). You get:

| Folder or file | What it is for |
|---|---|
| `GUIDE_SCENARIOS.md` | this guide |
| `SCENARIOS.md` | the 16 scenarios: context and what you learn |
| `RESULTATS.md` | what every calculation must give (number of checks, failing ones) |
| `1_projets/` | one **.hydra** file per scenario = a whole project, ready to open |
| `2_fichiers_a_importer/` | the files "received" (long profile, EPANET network, survey, Excel bill of prices…) to practise imports |
| `3_exercices/` | sheets of values to type **by hand**, and their solutions (.hydra) |
| `4_exemple_dossier/` | the APD file set (zip) of a whole project, as handed to the client |

**A .hydra file** = a saved project (its values and input files). Keep it, e-mail it, reopen it
any time. Results are not inside: click **Calculer** and they come back, identical.

The scenario list is the table of the French Part 0 (01 to 16). All 8 catalogue reservoir types
are covered (02 to 09).

## Part 1 – Install Hydra (once)

Details: `docs/INSTALL_WINDOWS.md` in the Hydra folder. In short:

1. Install **Python 3.11 or newer** from <https://www.python.org/downloads/>; on the first screen
   **tick « Add python.exe to PATH »**, then « Install Now ».
2. Open the Hydra folder (e.g. `C:\Users\Lenovo\Desktop\hydra\hydra-etudes`), then `windows`.
3. Double-click **`installer.bat`**, wait for « Installation terminee », press a key. A
   **Hydra Studio** icon appears on the desktop.

## Part 2 – Open Hydra Studio (every day)

1. Double-click **Hydra Studio** on the desktop (or `windows\hydra-studio.bat`).
2. A black window opens: **keep it open** while you work. The browser opens Hydra Studio
   (`http://127.0.0.1:8000`).
3. To stop Hydra, close the black window.

The left menu: **Projets** at the top, then the 8 steps of the open project:
**Projet → Données → Besoins → Ouvrages → Calcul → Note de calcul → Plans et 3D → Dossier**
(project, data, demand, structures, calculation, calculation note, drawings and 3D, file set).

## Part 3 – Put the scenarios into Hydra

**Method A – all at once (recommended).** In the Hydra folder, `windows`, double-click
**`scenarios.bat`**. The 16 scenarios are added to « Mes projets » (my projects). A scenario
already there is left as it is (your changes are kept).

**Method B – one by one.** **Projets** → card **« Importer un projet .hydra »** → choose a file
of `1_projets\`, e.g. `s03-brise-charge-zaghouan.hydra`. The project opens.

## Part 4 – First full tour with scenario 03 (break-pressure chamber, 10 minutes)

1. **Projets** → row « Brise-charge … Zriba (Zaghouan) » → **Ouvrir** (open).
2. **Projet**: name, client (CRDA), mission (APS), governorate, délégation and **criteria
   profile** (`dggree` = DGGREE rules). Nothing to change.
3. **Données** (data): every value shows its **origin**: « valeur DEMO » = invented for training;
   « valeur par défaut » = software default, to confirm; « valeur saisie » = typed by you;
   « importé d'un fichier » = read from a file. To change a value: click the box, type, **Enter**.
4. **Ouvrages** (structures): the chamber and its form (flow, upstream head, floor level,
   retention time, water depth), with the unit of each field.
5. **Calcul**: click **Calculer**. In under a second: « Étapes tracées 15 » (steps),
   « Vérifications conformes 3 / 3 » (checks passed). Green = all good.
6. **Note de calcul**: the 12 chapters of the justification (formula, values, result, reference,
   verdict). **« Télécharger la note (Word) »** downloads the .docx; **« Créer le PDF »** needs
   LibreOffice.
7. **Plans et 3D**: drawings (DXF) and the 3D model. Click any part to see all its values.
8. **Dossier**: choose the mission, **« Construire le dossier »** → a zip with the transmittal,
   the project, notes and drawings. **« Télécharger le projet seul (.hydra) »** = the project's
   save file, to keep or send.

## Part 5 – Exercises: type a project by hand

Open `3_exercices\FICHES_EXERCICES.md` (Notepad, or drag it into the browser). Exercise 1
(100 m3 semi-buried tank, Souk Lahad):

1. **Projets** → card **« Nouveau projet »**: type **Nom**, choose **Maître d'ouvrage**,
   **Mission**, **Profil de critères** from the sheet → **Créer**.
2. **Projet**: fill **Gouvernorat**, **Délégation**, **EPSG**.
3. **Ouvrages** → **« Ajouter un ouvrage »**: Type = « Réservoir ou ouvrage (catalogue) »,
   **Réservoir ou ouvrage** = « Réservoir circulaire semi-enterré », **Nom** → **Ajouter**.
4. Type each value of the sheet in its field (Enter after each). The badge becomes « valeur
   saisie ».
5. **Calcul** → **Calculer**. Compare with row `e01-…` of `RESULTATS.md`.
6. To compare with the solution: **Importer un projet .hydra** →
   `3_exercices\solutions\e01-semi-enterre-kebili.hydra`.

Exercise 2: type, calculate, then **change the flow** and go back to **Calcul**: « Les données
ont changé depuis ce calcul : à relancer » (data changed: run again). Exercise 3: type, calculate,
open **Plans et 3D**, then **Dossier** → APD → **Construire le dossier**.

## Part 6 – Import received files

The files of `2_fichiers_a_importer\<scenario>\` imitate what a design office receives.

- **EPANET network (.inp), scenario 12**: new project, **EPSG = 22391**, then **Données** →
  **« Importer un fichier »** → Type « Réseau (EPANET .inp, GeoJSON, …) » → the .inp → **Importer**
  → **Calcul**. The 14 failing checks « DE / PN par défaut » teach that **an .inp file has no
  outer diameter or PN**, only the inner diameter: type them, or import a GIS file that has them
  (scenario 14, GeoJSON).
- **Survey points (CSV), scenario 14**: Type « Points de levé topographique » → the .csv (`;`
  separator, decimal comma, as surveyors send it). 169 points, summary in **Données**.
- **Bill of prices (BPU, Excel), scenario 14**: Type « Bordereau des prix unitaires ». Template:
  link « bordereau des prix (Excel) » in **Données**.
- **Values changed in Excel, scenario 14**: Type « Valeurs du projet (Excel) ». Only changed rows
  are read (here population and soil bearing).
- **Long profile (CSV), scenarios 10 and 11**: **Ouvrages** → add « Conduite sur son profil en
  long (CSV) »; in its card « Ajouter un fichier »: the .csv, then the .meta.json. In **Données**
  add `<ouvrage>.Q_l_s` (flow, L/s) and `<ouvrage>.H0_m_ngt` (start head, m), else Hydra uses
  DEMO values and says so.
- **Profile typed in Excel, scenario 16**: add « Profil en long à importer », then the .xlsx and
  .meta.json files.

## Part 7 – Read the results (and the intended failures)

« Vérifications conformes 122 / 123 » = one red check. Click « 1 vérification(s) non
satisfaite(s) » to see which, then find it in the **Note de calcul**. `RESULTATS.md` explains each
failure in plain words. Some are **intended**, to learn to fix them: 01 tower too short (set
`chateau.tower_height_m` to 21 and run again), 09 roof under soil and uplift by groundwater,
11 water hammer at instant closure, 12 DE / PN missing in the .inp, 13 differences of the real
2001 study.

## Part 8 – Save and reuse projects

- Everything is **saved automatically** in the `projects` folder of Hydra (one folder per
  project). Closing the browser loses nothing.
- Reopen: **Projets** → **Ouvrir**. Keep or send a copy: **Dossier** → « Télécharger le projet
  seul (.hydra) ». Start from an existing project: import its .hydra and change values.
- Back up the `projects` folder now and then (USB key, disk).

## Part 9 – Common problems

| What you see | What to do |
|---|---|
| Browser: « Impossible d'accéder au site » | the black window was closed: start Hydra Studio again |
| « Python est introuvable » while installing | reinstall Python with « Add python.exe to PATH » ticked |
| « Calcul en cours… » for a long time | normal for scenario 15 (variants, 2–4 min) and rectangular tanks (about 40 s) |
| « valeur proposée par l'IA : à valider » | **Données** → **Valider** next to the value |
| Red message in French | it names the value or file at fault: fix it and try again |

## Part 10 – Next (real data)

Scenario values live in `data/scenarios/scenarios.yaml`. When the real data arrive (drawings,
surveys, bills of prices, studies), the DEMO values are replaced (origin « donnée du maître
d'ouvrage » or « importé d'un fichier ») and the pack is rebuilt with
`python -m hydra_etudes scenarios`.
