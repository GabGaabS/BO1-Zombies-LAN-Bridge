@echo off
setlocal
if not exist "%ProgramFiles%\PowerShell\7\pwsh.exe" (
  echo PowerShell 7 est requis pour le panneau LAN + Amis.
  pause
  exit /b 1
)
"%ProgramFiles%\PowerShell\7\pwsh.exe" -NoLogo -NoProfile -STA -File "%~dp0tools\Show-T5ZRHost.ps1"
if errorlevel 1 pause
