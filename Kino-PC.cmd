@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
python -B -u -E -s -S -m tools.lan_bridge.connected_pc --guided
set "result=%errorlevel%"
pause
exit /b %result%
