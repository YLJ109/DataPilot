$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$backendRoot = Join-Path $projectRoot 'backend'
$pythonPath = Join-Path $backendRoot '.venv/Scripts/python.exe'

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'DataPilot backend/.venv is missing. Install the project dependencies first.'
}

$listener = Get-NetTCPConnection -State Listen -LocalPort 8001 -ErrorAction SilentlyContinue
if ($listener) {
    throw 'Port 8001 is occupied. No existing service was stopped. Check its owner before starting DataPilot.'
}

$previousWorker = $env:WORKER_ENABLED
Push-Location -LiteralPath $backendRoot
try {
    # API startup must not consume the historical analysis queue.
    $env:WORKER_ENABLED = 'false'
    Write-Host "DataPilot API: http://127.0.0.1:8001/docs"
    Write-Host "Backend directory: $backendRoot"
    & $pythonPath -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
    if ($LASTEXITCODE -ne 0) { throw "DataPilot API exited with code $LASTEXITCODE" }
}
finally {
    $env:WORKER_ENABLED = $previousWorker
    Pop-Location
}
