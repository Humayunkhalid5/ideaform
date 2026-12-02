@echo off
rem Double-click to start IdeaForm: API on http://localhost:8000, web app on http://localhost:3000
cd /d "%~dp0"
start "IdeaForm API" powershell -NoExit -Command "$host.UI.RawUI.WindowTitle='IdeaForm API'; Set-Location backend; .\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
start "IdeaForm web" powershell -NoExit -Command "$host.UI.RawUI.WindowTitle='IdeaForm web'; Set-Location frontend; $env:NEXT_PUBLIC_API_URL='http://localhost:8000'; npm run dev"
timeout /t 12 /nobreak >nul
start "" http://localhost:3000
