# Stage 1 local smoke test. Later stages extend this script.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run install_dependencies.ps1 first.' }
Push-Location -LiteralPath $Root
try {
    & $python -m reviewlens doctor
    if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
} finally { Pop-Location }
