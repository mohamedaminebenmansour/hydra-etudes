# Hydra Études: beginner guide (Windows)

> **PROTOTYPE, NOT FOR CONSTRUCTION.** Most coefficients and prices are DEMO values.
> Every result must be checked by a qualified engineer.

This guide is for someone who has never used a terminal. Follow the steps in order.
Every command goes in **PowerShell**. Copy it, paste it with a right-click, then press **Enter**.

Your project folder is:

```
C:\Users\Lenovo\Desktop\hydra\hydra-etudes
```

---

## Part 1. Get the latest version (do this each time)

### 1.1 Open PowerShell in the project folder

1. Open the folder `C:\Users\Lenovo\Desktop\hydra\hydra-etudes` in the File Explorer.
2. Click in the address bar at the top, type `powershell`, press **Enter**.
   A blue (or black) window opens, already in the right folder.

To check, type `pwd` and press Enter. It must show `...\hydra\hydra-etudes`.

### 1.2 Download the new code

```
git checkout streamlit-app
git pull
```

- `git checkout streamlit-app` puts you on the working branch (where all the merged work is).
- `git pull` downloads the new code from GitHub.

If `git pull` says *"Your local changes would be overwritten"*, type `git stash`, then `git pull` again.
(`git stash` keeps your changes aside. `git stash pop` brings them back.)

The pack folders (`-pack-v9`...) and your private files in `data\real\` are never touched by git.

---

## Part 2. Activate the Python environment

The project already has its own Python, in the folder `.venv`. You must "activate" it in **every new
PowerShell window**:

```
.venv\Scripts\Activate.ps1
```

When it works, the line starts with `(.venv)`.

**If you get a red error "running scripts is disabled on this system"**, type this once, answer `Y`,
then try again:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then set the text encoding (also in every new window):

```
$env:PYTHONUTF8 = "1"
```

---

## Part 3. Install or update the packages

There is no `requirements.txt`: the list of packages is in `pyproject.toml`. Run this after each
`git pull` (it is fast when nothing changed):

```
python -m pip install -e ".[dev,ocr,ifc]"
```

What the words in the brackets add:

| Extra | What for |
|---|---|
| `dev` | the tests (`pytest`) |
| `ocr` | reading scanned "profil en long" PDFs (also needs Tesseract, Part 7) |
| `ifc` | the button « Télécharger la maquette IFC » on the 3D tank page |

If the `ifc` part fails to install, run `python -m pip install -e ".[dev,ocr]"` instead. Everything
works except the IFC download.

### Optional: check that all is fine

```
python -m pytest -q
```

It takes about 5 minutes. A few tests can fail on some computers (a handful of known ones: file
permissions, OCR fake engine, coordinate rounding). Hundreds of green passes mean the install is good.

---

## Part 4. Start the Studio (the web application)

```
python -m hydra_etudes studio
```

- Your browser opens on **http://127.0.0.1:8000**. If not, open that address yourself.
- The Studio runs **only on your computer**. Nothing is sent online.
- Keep the PowerShell window open while you use the Studio.
- To stop it: click in the PowerShell window and press **Ctrl + C**.

If it says the port is busy, use another one: `python -m hydra_etudes studio --port 8001`
and open http://127.0.0.1:8001.

---

## Part 5. Tour of the Studio

The menu on the left is a list of pages, sorted in groups. Click a page to open it. Each page shows the
results, and a click on a value shows **how it was calculated** (formula, inputs, reference).
A green mark means the check is satisfied, red means it is not.

### 5.1 The demo water tower (first pages, no group title)

This is the elevated tank (château d'eau) study, step by step:

| Page | What you see |
|---|---|
| **Projet** | the input data of the study |
| **Vue d'ensemble** | summary of every step |
| **Hydraulique**, **EPANET** | volume, levels, the EPANET demo network |
| **Géométrie**, **Charges** | sizes of the tank, loads (water, wind, earthquake) |
| **Structure**, **Ferraillage**, **Fondation** | forces, reinforcement (BAEL), foundation |
| **Vérifications** | every check in one list |
| **Livrables** | the files made: drawings (DXF), Excel, calculation note (Word) |
| **Validation** | the engine compared with the hand-calculated reference cases |

### 5.2 Group « Réseau » (pipe studies from profiles)

Results of `reseau-batch` (see Part 6): **Synthèse des profils**, **Profil en long**, **Adduction**,
**Équipements**, **Coup de bélier**, **Carte**, **Livrables réseau**.
It is empty until you have run `reseau-batch` on your profiles.

### 5.3 Group « Étude Chaâmba »

A complete real water supply (AEP) study: **Besoins**, **Réservoir**, **Pompage**, **Réseau – Schéma**,
**Réseau – Carte**, **Coup de bélier**, **Quantités**, and **Comparaison avec l'étude** (our results
against the real study).

### 5.4 Group « Nouveau réservoir »

Design a new reservoir by answering questions:
**Questions** → **Besoin & niveaux** → **Types possibles** → **Variantes** → **Comparaison** (the 3
finalists) → **Variante retenue** → **Sensibilité** → **Risques & durabilité** → **Revue ingénieur** →
**Livrables**.

### 5.5 Group « Réservoir : maquette 3D », page « Cuve rectangulaire 3D » (new)

A rectangular reinforced-concrete tank with its valve chamber, in 3D.

- **Turn the view**: drag with the mouse, or use the arrows. « Vue initiale » brings it back.
- **Couches**: tick or untick Structure, Eau, Armatures, Canalisations, Chambre, Accès et sécurité,
  Terrain, Terrassement et drainage.
- **Coupe**: cut the tank (longitudinale or transversale) to see inside.
- **Heure** + **Lecture**: plays the water level over the day.
- **Click a part**: the panel shows « Dimensionnée par : » with the calculation steps that gave its size.
- Top figures: Volume utile, Acier des voiles, Tassement, Chambre des vannes, Épreuve d'étanchéité.
- **« Télécharger la maquette IFC »**: downloads a BIM file (IFC4). Open it in a free viewer such as
  BIMcollab Zoom or BlenderBIM. Each element carries its calculation steps.

The 3D view needs internet the first time (it loads the Three.js library). If you see « La vue 3D n'a
pas pu se charger », check your connection and refresh the page (F5).

### 5.6 Group « Réseau depuis la carte »

Draw a network on a map. Pages: **Carte** (the editor), **Contrôles**, **Altitudes**, **Demandes**,
**Calcul**, **Dimensionnement**, **Profils**, **Équipements & PN**, **Quantités & coût**, **Livrables**.
The map background and the ground levels (OpenTopography) are downloaded only when you click for them.

### 5.7 Group « Profil en long » (pack 9)

Import any "profil en long" drawing and get the full study.

1. **Importer**: drop a file (PDF, DXF, DWG, CSV, XLSX). Each read value gets a colour:
   green = confirmed, blue = repaired, **red = to review**. Click a red cell: you see the piece of the
   drawing it came from. Type the right value. When no red cell is left, click **« Valider la lecture »**.
2. **Données du projet**: answer the missing data (flow, pump head, closing time...).
3. **Profil**: the profile and the proposed line.
4. **Profondeur & pente**: cover depth, slopes, and the **optimised line**.
5. **Pression & PN**, **Coup de bélier**, **Quantités & coût**: the results.
6. **Livrables**: download the files.

To try it without your own data, drop `data\demo\DEMO_profil_synthetique.csv`.

---

## Part 6. Run studies from the command line (without the Studio)

Same PowerShell window, venv active. Results go to the folder `outputs\`.

| What | Command |
|---|---|
| Demo water tower | `python -m hydra_etudes demo` |
| Check the engine against reference cases | `python -m hydra_etudes validate` |
| One pipe from a profile | `python -m hydra_etudes reseau data\demo\DEMO_profil_synthetique.csv` |
| **All pipes of a folder** + one summary table | `python -m hydra_etudes reseau-batch data\demo` |
| Your real profiles | `python -m hydra_etudes reseau-batch data\real\profiles` |
| Any profile drawing → full study (pack 9) | `python -m hydra_etudes profil data\demo\DEMO_profil_synthetique.csv` |
| Network drawn on a map | `python -m hydra_etudes reseau-carte data\demo\reseau_carte_demo.json` |
| New reservoir | `python -m hydra_etudes nouveau-reservoir data\demo\nouveau_reservoir.yaml` |
| Whole Chaâmba AEP study | `python -m hydra_etudes etude-aep data\real\chaamba\project.yaml` |

About `reseau-batch`:

- It writes one folder per pipe and a summary: `reseau-synthese.xlsx` (open it in Excel).
- At the end it prints "Synthèse : ..." with the path of the summary.
- "Non vérifié" lines are results (a check that fails), not crashes.
- Close the Excel summary before running again, or it cannot be rewritten.
- Then start the Studio: the group « Réseau » shows these results.

Add `--help` after any command to see its options, for example `python -m hydra_etudes profil --help`.

---

## Part 7. Optional: reading scanned PDFs (pack 9)

Some "profil en long" PDFs are only drawings (no text inside). To read them, the Studio needs the free
OCR program **Tesseract**.

### 7.1 Install Tesseract

1. Go to **https://github.com/UB-Mannheim/tesseract/wiki**.
2. Download the Windows installer (`tesseract-ocr-w64-setup-....exe`).
3. Run it and keep the default folder: `C:\Program Files\Tesseract-OCR`.
   (The project looks there by itself. No other setting is needed.)
4. Check, in a **new** PowerShell window:

   ```
   & "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
   ```

   It prints a version number.

### 7.2 Rename the Guattar PDF

The tests expect the file name without spaces. In PowerShell, in the project folder:

```
Rename-Item "data\real\guattar\PROFIL ABD FINAL.pdf" "PROFIL_ABD_FINAL.pdf"
```

Note: this PDF may hold only **1 of the 4 sheets** of the profile. The study will cover only that part.
If you have the other sheets, put them in the same folder.

### 7.3 Try it

- In the Studio: **Profil en long → Importer**, drop `PROFIL_ABD_FINAL.pdf`, then review the red cells.
- Or: `python -m hydra_etudes profil "data\real\guattar\PROFIL_ABD_FINAL.pdf"`
- Or run the OCR tests: `python -m pytest -q tests\test_m14_ocr.py`

---

## Quick reminder (every day)

```
cd C:\Users\Lenovo\Desktop\hydra\hydra-etudes
git pull
.venv\Scripts\Activate.ps1
$env:PYTHONUTF8 = "1"
python -m pip install -e ".[dev,ocr,ifc]"
python -m hydra_etudes studio
```

Open http://127.0.0.1:8000. Stop with **Ctrl + C**.

## Common problems

| Problem | Fix |
|---|---|
| `python` not found | activate the venv first (`.venv\Scripts\Activate.ps1`) |
| "running scripts is disabled" | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `No module named hydra_etudes` | run `python -m pip install -e ".[dev,ocr,ifc]"` in the project folder |
| Strange characters (Ã©) | `$env:PYTHONUTF8 = "1"` |
| IFC button gives an error | `python -m pip install ifcopenshell` |
| OCR says Tesseract is missing | Part 7.1 |
| A page is empty in « Réseau » | run `reseau-batch` first (Part 6) |
| "Permission denied" on an .xlsx | close the file in Excel and run again |
