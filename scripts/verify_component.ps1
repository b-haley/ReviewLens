[CmdletBinding()]
param(
    [ValidateSet('core','web','desktop','marketplace','testing','ml','database','docs','all')][string]$Component='core',
    [switch]$Preview,
    [switch]$FixImports,
    [switch]$WithDatabase,
    [switch]$WithML,
    [ValidateSet('offscreen','windows')][string]$QtPlatform='offscreen'
)
$ErrorActionPreference='Stop'
$Root=Split-Path -Parent $PSScriptRoot
$Python=Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Existing .venv required.' }
$ArgsList=@((Join-Path $PSScriptRoot 'verify_component.py'),$Component,'--qt-platform',$QtPlatform)
if ($Preview) { $ArgsList+='--preview' }
if ($FixImports) { $ArgsList+='--fix-imports' }
if ($WithDatabase) { $ArgsList+='--with-database' }
if ($WithML) { $ArgsList+='--with-ml' }
& $Python @ArgsList
if ($LASTEXITCODE -ne 0) { throw "Component verification failed: $LASTEXITCODE" }
