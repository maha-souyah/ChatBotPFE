@echo off
rem One-command start (Windows): creates a virtual environment on the first run, then opens the app.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
if not exist .venv\Scripts\python.exe (
  echo First run: installing dependencies...
  python -m venv .venv || (echo Installation failed. & pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (echo Installation failed. & pause & exit /b 1)
)
if not exist .env copy .env.example .env >nul
start "" http://localhost:8000
.venv\Scripts\python web_app.py --port 8000 %*
