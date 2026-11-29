Set-Location $PSScriptRoot
& "$PSScriptRoot\.venv\bin\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000
