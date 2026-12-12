@echo off
cd /d "%~dp0"
echo Starting the crosshair. F7 = save a picture when the crosshair is wrong, F8 on/off, F9 recenter, F10 quit.
echo A log is saved to reticle_log.txt in this folder.
python reticle_overlay.py --verbose --log
echo.
echo Stopped. You can close this window.
pause
