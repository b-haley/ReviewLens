# Requires explicit database initialization and migration by the developer.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $Root '.venv/Scripts/python.exe'
Push-Location -LiteralPath $Root
try {
    & $python -m reviewlens doctor
    if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
    & $python -m reviewlens db smoke
    if ($LASTEXITCODE -ne 0) { throw 'Database smoke failed.' }
    Write-Host 'STAGE 2 OK' -ForegroundColor Green
} finally { Pop-Location }
