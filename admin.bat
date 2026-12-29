@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\admin.ps1"
if errorlevel 1 pause
