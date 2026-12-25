@echo off
rem Hydra - update (plan phase 7): get the latest version with git, then reinstall.
chcp 65001 >nul
cd /d "%~dp0.."
where git >nul 2>nul || (echo  git est introuvable : installez Git for Windows. & pause & exit /b 1)
echo  Telechargement de la derniere version ...
git pull || (echo  git pull a echoue : voir le message au-dessus. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe (
  echo  Lancez maintenant windows\installer.bat
  pause
  exit /b 0
)
.venv\Scripts\python.exe -m pip install -e . --quiet || (echo  Reinstallation impossible. & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install -e .[outils] --quiet >nul 2>nul || echo  (outils libres non installes : le reste fonctionne)
echo  A jour. Relancez "Hydra Studio".
pause
