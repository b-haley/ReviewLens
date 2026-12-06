# Prepare local configuration. Use the root setup to install application dependencies.
[CmdletBinding()]
param([switch]$InstallDependencies, [switch]$InstallBrowser)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if ($InstallDependencies -or $InstallBrowser) {
    & (Join-Path $Root 'setup.ps1') -SkipDatabase -SkipML -WithSemantic -SkipBrowser:(-not $InstallBrowser)
    return
}
Push-Location -LiteralPath $Root
try {
    $python = Join-Path $Root '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $python -PathType Leaf) {
        & $python scripts/prepare_local.py
    } else {
        & uv run --no-project --python 3.12 python scripts/prepare_local.py
    }
    if ($LASTEXITCODE -ne 0) { throw 'Local configuration setup failed.' }
} finally { Pop-Location }
