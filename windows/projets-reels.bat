@echo off
rem Hydra Studio - add the owner's private projects to "Mes projets" (data\real\scenarios_reels.yaml,
rem never in git), with their scenarios "et si...". A project already in the list is not touched.
chcp 65001 >nul
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  echo  Hydra n'est pas encore installe : double-cliquez d'abord windows\installer.bat
  pause
  exit /b 1
)
if not exist data\real\scenarios_reels.yaml (
  echo  Fichier data\real\scenarios_reels.yaml absent de cet ordinateur.
  pause
  exit /b 1
)
echo  Ajout des projets reels et calcul ^(environ 10 minutes, laissez cette fenetre ouverte^) ...
.venv\Scripts\python.exe -m hydra_etudes scenarios --fichier data\real\scenarios_reels.yaml --installer
echo.
echo  Termine. Ouvrez Hydra Studio : les projets sont dans "Projets".
pause
