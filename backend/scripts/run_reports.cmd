@echo off
REM Windows Task Scheduler entry point for the automatic health reports (see backend/README.md, "Health reports").
REM Runs from the backend folder with its virtual environment and appends everything to logs\reports.log
REM (ids and statuses only, never health values). The logs folder is kept out of git by its own .gitignore.
cd /d "%~dp0.."
if not exist "logs" mkdir "logs"
if not exist "logs\.gitignore" (echo *) > "logs\.gitignore"
".venv\Scripts\python.exe" -m scripts.run_reports %* >> "logs\reports.log" 2>&1
exit /b %errorlevel%
