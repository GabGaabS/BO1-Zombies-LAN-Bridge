@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
set "mode="
if /i "%~1"=="--legacy" set "mode=--legacy"
if not "%~1"=="" if "%mode%"=="" exit /b 2
if "%~1"=="" (
  echo Envoi ponctuel du journal complet du dernier test BO1 sur le Debian.
  echo 1. Nouveau menu LAN
  echo 2. Ancien test connect
  echo 3. Annuler
  choice /C 123 /N
  if not errorlevel 1 exit /b 0
  if errorlevel 3 exit /b 0
  if errorlevel 2 set "mode=--legacy"
)
pushd "%~dp0" || exit /b 1
call .\Kino-Sync.cmd %mode%
set "result=%errorlevel%"
popd
pause
exit /b %result%
