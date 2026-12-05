$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Resolve-Path (Join-Path $ScriptDir "..")
Set-Location $BackendDir

if (Test-Path (Join-Path $BackendDir ".venv\Scripts\python.exe")) {
    $Py = Join-Path $BackendDir ".venv\Scripts\python.exe"
} elseif (Test-Path (Join-Path $BackendDir "..\.venv\Scripts\python.exe")) {
    $Py = Join-Path $BackendDir "..\.venv\Scripts\python.exe"
} else {
    $Py = "python"
}

$ServerPort = if ($env:SERVER_PORT) { $env:SERVER_PORT } else { "8000" }
$ClientPort = if ($env:CLIENT_PORT) { $env:CLIENT_PORT } else { "8001" }

Write-Host "[run.ps1] Initializing SQLite schema and seeding catalog..."
& $Py -m app.db
& $Py -m scripts.seed

$Procs = @()
try {
    Write-Host "[run.ps1] Starting CKKS Store Server on http://localhost:$ServerPort ..."
    $Procs += Start-Process -FilePath $Py -ArgumentList "-m","uvicorn","app.server.main:app","--host","127.0.0.1","--port",$ServerPort,"--reload" -NoNewWindow -PassThru

    if (Test-Path (Join-Path $BackendDir "app\client\main.py")) {
        Write-Host "[run.ps1] Starting Local Client Crypto Service on http://localhost:$ClientPort ..."
        $Procs += Start-Process -FilePath $Py -ArgumentList "-m","uvicorn","app.client.main:app","--host","127.0.0.1","--port",$ClientPort,"--reload" -NoNewWindow -PassThru
    } else {
        Write-Host "[run.ps1] Note: app/client/main.py not present yet (P1 scope); skipping port $ClientPort."
    }

    Wait-Process -Id ($Procs | ForEach-Object { $_.Id })
} finally {
    foreach ($p in $Procs) {
        if (-not $p.HasExited) {
            Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        }
    }
}
