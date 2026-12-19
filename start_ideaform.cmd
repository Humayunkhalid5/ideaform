@echo off
rem Double-click to start IdeaForm: database on localhost:5434, API on http://localhost:8000,
rem web app on http://localhost:3000, admin API on http://localhost:8001 (window "IdeaForm Admin API")
rem and admin portal on http://localhost:3001 (window "IdeaForm Admin web"). Uses scripts\run_local.ps1, which also applies new
rem database migrations, so every pulled change is live (the old shortcut pointed at a
rem backend\.venv that does not exist and skipped the database and migrations).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_local.ps1
if errorlevel 1 (
  echo.
  echo IdeaForm could not start. Read the message above.
  pause
  exit /b 1
)
timeout /t 12 /nobreak >nul
start "" http://localhost:3000
