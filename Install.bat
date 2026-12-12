@echo off
setlocal
cd /d "%~dp0"
title Reticle Overlay installer
echo.
echo  Reticle Overlay - simple installer
echo  ----------------------------------

set "PY="
where py >nul 2>nul && py -3.12 -c "import sys" >nul 2>nul && set "PY=py -3.12"
if not defined PY (
  where python >nul 2>nul && python -c "import sys;sys.exit(0 if sys.version_info[:2]>=(3,10) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo  Python 3.12 was not found.
  where winget >nul 2>nul
  if errorlevel 1 (
    echo  Please install Python 3.12 from https://www.python.org/downloads/ and run this again.
    echo  Tick "Add python.exe to PATH" in its installer.
    pause & exit /b 1
  )
  choice /m " Install Python 3.12 now with winget"
  if errorlevel 2 ( echo  Cancelled. & pause & exit /b 1 )
  winget install -e --id Python.Python.3.12
  echo.
  echo  Python is installed. Close this window and run Install.bat once more.
  pause & exit /b 0
)

echo  Using: %PY%
echo  Installing numpy and mss...
%PY% -m pip install --quiet --disable-pip-version-check numpy mss
if errorlevel 1 ( echo  Could not install the packages. Check your internet. & pause & exit /b 1 )

echo  Making the desktop shortcut...
%PY% -c "import reticle_app as a; print('  ok' if a.app_shortcut(a.desktop_folder()) else '  could not create it')"

echo.
echo  Done. Open "Reticle Overlay" on your desktop.
choice /m " Open it now"
if errorlevel 2 exit /b 0
start "" %PY:python=pythonw% "%~dp0ReticleApp.pyw"
