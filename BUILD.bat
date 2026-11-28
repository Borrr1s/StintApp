@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File build_portable.ps1 && powershell -NoProfile -ExecutionPolicy Bypass -File build_installer.ps1
pause
