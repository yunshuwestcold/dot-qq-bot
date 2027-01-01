@echo off
title Dot QQ Read-Only Diagnostics 0.3.3.4
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -I -X utf8 scripts\qq_panel.py --diagnose
) else (
  echo Missing .venv. Run this file in the installed Dot project.
)
pause
