Set-Location "$PSScriptRoot\backend"
& "$PSScriptRoot\backend\.venv\bin\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000
