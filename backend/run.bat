@echo off
cd /d "%~dp0"
"%~dp0\.venv\bin\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000
