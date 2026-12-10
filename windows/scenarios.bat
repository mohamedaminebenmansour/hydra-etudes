@echo off
rem Hydra Studio - add the training scenarios to "Mes projets" (docs/GUIDE_SCENARIOS.md).
rem Double-click this file once. It builds the pack of scenarios (data/scenarios/scenarios.yaml)
rem and adds each scenario project to the Studio. A scenario already in the list is not touched.
chcp 65001 >nul
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  echo  Hydra n'est pas encore installe : double-cliquez d'abord windows\installer.bat
  pause
  exit /b 1
)
echo  Ajout des scenarios de formation dans "Mes projets" ...
.venv\Scripts\python.exe -m hydra_etudes scenarios --sans-calcul --installer
echo.
echo  Termine. Ouvrez Hydra Studio : les scenarios sont dans "Projets".
echo  Le pack (guide, fichiers a importer, exercices) est dans outputs\hydra-pack-scenarios.zip
pause
