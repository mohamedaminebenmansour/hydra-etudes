@echo off
rem Hydra Studio - start (plan phase 7). Opens the Studio in the browser; keep this window open
rem while you work, close it to stop Hydra. The first start creates an example project.
chcp 65001 >nul
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  echo  Hydra n'est pas encore installe : double-cliquez d'abord windows\installer.bat
  pause
  exit /b 1
)
echo  Hydra Studio demarre ... (fermez cette fenetre pour l'arreter)
.venv\Scripts\python.exe -m hydra_etudes.launcher
pause
