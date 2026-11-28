@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PY=%~dp0python\python.exe"
if not exist "%PY%" set "PY=%~dp0StintAPP\python\python.exe"
if not exist "%PY%" (
  where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
)

set "IP="
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do if not defined IP set "IP=%%a"
set "IP=%IP: =%"

echo ============================================
echo  StintAPP: Pit Wall + stint timer
echo  Этот ПК:        http://localhost:8765/
if defined IP echo  Другие ПК/OBS:  http://%IP%:8765/
echo  Закрой окно, чтобы остановить.
echo ============================================

start "" "http://localhost:8765/"
%PY% "%~dp0ac_bridge.py" --mode auto %*
if errorlevel 1 (
  echo.
  echo Не запустилось. Нужен Python 3 или папка python\ рядом с этим файлом.
  pause
)
