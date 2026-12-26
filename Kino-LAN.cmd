@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -B -u tools\lan_bridge\lan_menu\run.py --launch
if errorlevel 1 pause
