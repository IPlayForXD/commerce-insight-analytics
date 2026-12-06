$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

Start-Process -FilePath "powershell" -WindowStyle Hidden -ArgumentList @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", (Join-Path $PSScriptRoot "start_api.ps1")
) -WorkingDirectory $ProjectRoot

$apiReady = $false
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    Start-Sleep -Seconds 2
    try {
        $health = Invoke-RestMethod `
            -Uri "http://127.0.0.1:8010/api/health" `
            -TimeoutSec 3
        if ($health.status -eq "ok") {
            $apiReady = $true
            break
        }
    } catch {}
}
if (!$apiReady) {
    throw "API did not become ready within 120 seconds."
}

Start-Process -FilePath "powershell" -WindowStyle Hidden -ArgumentList @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", (Join-Path $PSScriptRoot "start_ui.ps1")
) -WorkingDirectory $ProjectRoot

Start-Sleep -Seconds 3
Start-Process "http://127.0.0.1:8510"

