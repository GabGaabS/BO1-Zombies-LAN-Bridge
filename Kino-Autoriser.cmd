@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -B tools\lan_bridge\lan_menu\setup_guest.py authorize
pause
