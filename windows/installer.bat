@echo off
rem Hydra Studio - installation on Windows (plan phase 7, docs/INSTALL_WINDOWS.md). PROTOTYPE.
rem Double-click this file. It makes the Python environment .venv in the Hydra folder, installs
rem Hydra in it and puts a "Hydra Studio" shortcut on the desktop. Run it again after an update.
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
echo.
echo  Hydra Studio - installation (PROTOTYPE, pas pour la construction)
echo  Dossier : %CD%
echo.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython
%PY% -c "import sys; raise SystemExit(sys.version_info < (3, 11))" || goto oldpython
if not exist .venv\Scripts\python.exe (
  echo  1/4 Creation de l'environnement Python .venv ...
  %PY% -m venv .venv || goto fail
) else (
  echo  1/4 Environnement .venv deja present.
)
echo  2/4 Mise a jour de pip ...
.venv\Scripts\python.exe -m pip install --upgrade pip --quiet || goto fail
echo  3/4 Installation de Hydra (quelques minutes la premiere fois) ...
.venv\Scripts\python.exe -m pip install -e . --quiet || goto fail
.venv\Scripts\python.exe -m pip install -e .[ifc] --quiet >nul 2>nul || echo     (option IFC non installee : le reste fonctionne)
.venv\Scripts\python.exe -m pip install -e .[outils] --quiet >nul 2>nul || echo     (outils libres non installes : le reste fonctionne)
echo  4/4 Raccourci "Hydra Studio" sur le bureau ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Hydra Studio.lnk'); $s.TargetPath = '%CD%\windows\hydra-studio.bat'; $s.WorkingDirectory = '%CD%'; $s.Description = 'Hydra Studio (PROTOTYPE)'; $s.Save()" || echo     (raccourci non cree : lancez windows\hydra-studio.bat)
echo.
echo  Installation terminee. Double-cliquez "Hydra Studio" sur le bureau.
echo.
pause
exit /b 0

:nopython
echo  Python est introuvable.
echo  Installez Python 3.11 ou plus depuis https://www.python.org/downloads/
echo  et cochez "Add python.exe to PATH" pendant l'installation, puis relancez ce fichier.
pause
exit /b 1

:oldpython
echo  Il faut Python 3.11 ou plus (ou bien "python" ouvre le Microsoft Store).
echo  Installez Python depuis https://www.python.org/downloads/ puis relancez ce fichier.
pause
exit /b 1

:fail
echo.
echo  L'installation s'est arretee sur une erreur (voir les lignes au-dessus).
echo  Verifiez la connexion Internet puis relancez ce fichier.
pause
exit /b 1
