$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

& ".\.venv\Scripts\python.exe" -m streamlit run app/ui.py `
    --server.address 127.0.0.1 `
    --server.port 8510 `
    --browser.gatherUsageStats false

