# Verify an already initialized local database; does not apply migrations.
[CmdletBinding()]
param([switch]$TestDb)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run install_dependencies.ps1 first.' }
Push-Location -LiteralPath $Root
try {
    $dbArgs = @('-m', 'reviewlens', 'db', 'smoke')
    if ($TestDb) { $dbArgs += '--test' }
    & $python @dbArgs
    if ($LASTEXITCODE -ne 0) { throw 'Database smoke failed.' }
} finally { Pop-Location }
