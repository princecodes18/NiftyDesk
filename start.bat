@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul
if not errorlevel 1 (
  uv run --python 3.12 --frozen --no-dev python -m niftydesk %*
) else if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m niftydesk %*
) else (
  echo Install uv from https://docs.astral.sh/uv/ or set up .venv with the steps in README.md.
  pause
  exit /b 1
)
if errorlevel 1 (
  pause
  exit /b 1
)
