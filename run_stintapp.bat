@echo off
setlocal
cd /d "%~dp0"

set "EMBEDDED_PY=%~dp0StintAPP\python\python.exe"
if exist "%EMBEDDED_PY%" (
  "%EMBEDDED_PY%" "%~dp0ac_bridge.py" --mode auto %*
  exit /b %errorlevel%
)

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "%~dp0ac_bridge.py" --mode auto %*
) else (
  python "%~dp0ac_bridge.py" --mode auto %*
)
