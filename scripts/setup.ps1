# Prepare local configuration and optional dependencies without overwriting settings.
[CmdletBinding()]
param([switch]$InstallDependencies, [switch]$InstallBrowser)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $Root
try {
    if (-not (Test-Path -LiteralPath 'pyproject.toml' -PathType Leaf)) { throw 'ReviewLens project not found.' }
    function Copy-Template([string]$Source, [string]$Target) {
        if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) { throw "Missing template: $Source" }
        if (-not (Test-Path -LiteralPath $Target)) {
            Copy-Item -LiteralPath $Source -Destination $Target
            Write-Host "CREATED $Target"
        }
    }
    Get-ChildItem -LiteralPath 'config' -Recurse -File -Filter '*.example' | ForEach-Object {
        Copy-Template $_.FullName ($_.FullName -replace '\.example$', '')
    }
    Copy-Template '.env.example' '.env'
    Copy-Template 'compose.yaml.example' 'compose.yaml'
    foreach ($name in @('settings.json', 'launch.json')) {
        Copy-Template ".vscode/$name.example" ".vscode/$name"
    }
    if ($InstallDependencies -or $InstallBrowser) {
        & (Join-Path $Root 'install_dependencies.ps1') -Root $Root -InstallBrowser:$InstallBrowser
    }
    Write-Host 'Configuration ready. Set distinct database passwords in .env before starting Docker.'
    Write-Host 'No database migrations, commits or pushes performed.'
} finally { Pop-Location }
