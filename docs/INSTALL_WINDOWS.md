# Install and start Hydra Studio on Windows (plan phase 7)

> **PROTOTYPE, NOT FOR CONSTRUCTION.** Most coefficients and prices are DEMO values.

You need no terminal. Everything is a double-click in the File Explorer.

## 1. Once per computer: Python

1. Open <https://www.python.org/downloads/> and download Python 3.11 or a newer version.
2. Run the downloaded file. On its first screen, **tick « Add python.exe to PATH »**, then click
   « Install Now ».

## 2. Once per copy of Hydra: the installer

1. Open the Hydra folder, for example `C:\Users\Lenovo\Desktop\hydra\hydra-etudes`.
2. Open its folder `windows`.
3. Double-click **`installer.bat`**. A black window shows 4 steps. The first time takes a few
   minutes, because it downloads the libraries.
4. When it says « Installation terminee », press a key. A **Hydra Studio** icon is now on your desktop.

If Windows shows « Windows protected your PC », click « More info » then « Run anyway ». The file
only installs Hydra in the `.venv` folder inside the Hydra folder.

## 3. Every day: start Hydra

1. Double-click **Hydra Studio** on the desktop. If there is no icon, use `windows\hydra-studio.bat`.
2. A black window opens and stays open, and the browser opens Hydra Studio by itself.
3. Keep the black window open while you work. Close it to stop Hydra.

**The first start** creates the example project « Réservoirs du catalogue (village DEMO) » with
6 reservoirs and opens it. They are: château on a fût, château on columns, semi-buried tank,
buried rectangular tank, bâche de reprise and brise-charge. To try it:

1. Click **Calcul** in the menu, then **Calculer** under one reservoir.
2. Click **Note de calcul** to read the justification, in 12 chapters.
3. Click **Plans et 3D** to see the 3D. Click any part to see everything about it.
4. Click **Dossier** to download the zip of the mission.

Your projects are saved by themselves in the `projects` folder of Hydra. The list is in
**Projets**, at the top of the menu. To send a project to someone, use **Dossier**, then
« Télécharger le projet seul (.hydra) ».

## 4. Get a new version

Double-click `windows\mettre-a-jour.bat`. It downloads the latest version with git and reinstalls
Hydra. Your projects are not touched.

## What works without Internet

Everything, including the calculations and the 3D. The 3D library (Three.js) is included in
`studio/vendor`. Only the map backgrounds and some charts of the advanced pages download files.

## For the developer

- `hydra-studio` (after `pip install -e .`), `python -m hydra_etudes` with no command, and
  `python -m hydra_etudes.launcher` all start the same Studio.
- The first-run example is set by `first_run_example` in `config/projects.yaml`.
- The projects folder is `projects/`, or the folder named by the environment variable
  `HYDRA_PROJECTS_DIR`.
- The Streamlit app (`streamlit run src/hydra_etudes/app.py`) is no longer documented. The
  Studio replaces it.
- A real `.exe` installer (Inno Setup or PyInstaller) is not made. It has to be built on Windows.
  The `.bat` scripts do the same steps.
