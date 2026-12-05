@echo off
setlocal
cd /d "%~dp0"
REM Synthetic-only GUI demo. No input paths or production data.
if not "%~1"=="" (
  echo This demo accepts no arguments.
  exit /b 2
)
python -m scripts.bl002_review_demo_preview
if errorlevel 1 (
  echo Demo failed. Check Dash installation and local port 8065.
  pause
  exit /b 1
)
