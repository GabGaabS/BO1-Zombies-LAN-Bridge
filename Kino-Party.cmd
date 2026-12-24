@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "KINO_CONSOLE="
if not "%~2"=="" exit /b 2
if /i "%~1"=="--interactive-console" set "KINO_CONSOLE=--interactive-console"
if not "%~1"=="" if not defined KINO_CONSOLE exit /b 2
python -B -u tools\lan_bridge\lan_menu\run.py --install --launch --party %KINO_CONSOLE%
if errorlevel 1 pause
