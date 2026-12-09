@echo off
setlocal

rem Always run from this script's own folder, regardless of where it was double-clicked from.
cd /d "%~dp0"

echo Starting PhotonLog, the imaging database...
echo (this window shows the server log - closing it stops the page)
echo.

rem The first start installs what PhotonLog needs into .venv (once; the marker says it finished).
if not exist ".venv\installed.txt" (
  call :install
  if errorlevel 1 goto failed
)

rem After an update adds a library to requirements.txt, install what's new. A normal start skips this: the copy
rem kept in .venv from the last install still matches.
fc /b requirements.txt ".venv\requirements.txt" >nul 2>nul || call :update

rem The cards are rendered by Playwright's own Chromium build; this is a no-op once it is present,
rem but re-downloads it after a Playwright upgrade bumps the browser revision.
".venv\Scripts\python.exe" -m playwright install chromium

".venv\Scripts\python.exe" -m photonlog

pause
exit /b


:install
echo First start: installing what PhotonLog needs. This takes 5 to 10 minutes, only once.
echo.
set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(sys.version_info < (3, 13))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 13))" >nul 2>nul && set "PY=python"
if not defined PY (
  echo PhotonLog needs Python 3.13 or newer, and this computer doesn't have it.
  echo Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH" in the installer.
  exit /b 1
)
echo [1/4] Making PhotonLog's own Python folder (.venv)...
%PY% -m venv .venv || exit /b 1
echo [2/4] Installing the libraries (astropy, numpy, OpenCV, Playwright and the rest)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || exit /b 1
echo [3/4] Installing the browser that draws the cards and videos...
".venv\Scripts\python.exe" -m playwright install chromium || exit /b 1
echo [4/4] Downloading the fonts...
".venv\Scripts\python.exe" scripts\fetch_fonts.py || exit /b 1
copy /y requirements.txt ".venv\requirements.txt" >nul
echo Installed.> ".venv\installed.txt"
echo.
echo Installed. Starting PhotonLog...
echo.
exit /b 0



:update
echo PhotonLog's libraries have changed since the last start: installing what's new...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto update_failed
copy /y requirements.txt ".venv\requirements.txt" >nul
echo.
exit /b 0

:update_failed
echo Couldn't install them now, maybe this computer is offline. PhotonLog starts anyway and tries again next time.
echo.
exit /b 0

:failed
echo.
echo The installation did not finish. Fix what it says above, then double-click run_photonlog.bat again:
echo it carries on from where it stopped.
pause
exit /b 1
