# ReviewLens developer setup for Windows, PowerShell 5.1 or later.
[CmdletBinding()]
param(
    [switch]$Preview,
    [switch]$SkipDatabase,
    [switch]$SkipBrowser,
    [switch]$SkipML,
    [switch]$WithSemantic,
    [switch]$MigrateExisting,
    [string]$ModelArchive,
    [ValidateRange(10, 600)][int]$TimeoutSeconds = 180
)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed (exit $LASTEXITCODE)." }
}

if ($SkipML -and $ModelArchive) { throw 'Remove -SkipML to install the model archive.' }
if ($SkipDatabase -and $MigrateExisting) { throw 'Remove -SkipDatabase to apply migrations.' }
if ($Preview) {
    Write-Host 'Install locked dependencies in .venv, copy missing configuration and generate a new .env.'
    if (-not $SkipBrowser) { Write-Host 'Install Chromium in var/browser.' }
    if (-not $SkipDatabase) { Write-Host 'Start local PostgreSQL. Upgrade and verify test DB before upgrading a new main DB.' }
    if ($MigrateExisting) { Write-Host 'Upgrade a previously migrated main DB as requested.' }
    if (-not $SkipML) { Write-Host 'Install .venv-ml and verify the ABSA bundle if available.' }
    return
}
if ($ModelArchive) { $ModelArchive = (Resolve-Path -LiteralPath $ModelArchive).Path }
if ($env:OS -ne 'Windows_NT') { throw 'setup.ps1 targets Windows. See README for the project requirements.' }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'Install uv (winget install --id astral-sh.uv -e), reopen PowerShell and rerun setup.ps1.'
}
if (-not (Test-Path -LiteralPath (Join-Path $Root 'uv.lock') -PathType Leaf)) { throw 'Missing uv.lock.' }

$oldEnvironment = $env:UV_PROJECT_ENVIRONMENT
$oldBrowsers = $env:PLAYWRIGHT_BROWSERS_PATH
Push-Location -LiteralPath $Root
try {
    if (-not $SkipDatabase) {
        if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Install and start Docker Desktop first.' }
        if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT) { throw 'Select a local Docker Desktop context without DOCKER_HOST/DOCKER_CONTEXT overrides.' }
        $contextName = & docker context show
        if ($LASTEXITCODE -ne 0 -or $contextName -notin @('default','desktop-linux')) {
            throw 'Select a local Docker Desktop context.'
        }
        $dockerOs = & docker info --format '{{.OSType}}'
        if ($LASTEXITCODE -ne 0 -or $dockerOs -ne 'linux') { throw 'Start Docker Desktop with Linux containers and rerun setup.ps1.' }
        Invoke-Checked docker @('compose','version')
    }

    $env:UV_PROJECT_ENVIRONMENT = Join-Path $Root '.venv'
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Root 'var/browser'
    $sync = @('sync','--locked','--python','3.12','--group','ui','--group','dev')
    if ($WithSemantic) { $sync += @('--group','semantic') }
    Invoke-Checked uv $sync
    $python = Join-Path $Root '.venv/Scripts/python.exe'
    Invoke-Checked $python @('scripts/prepare_local.py')
    Invoke-Checked $python @('-m','reviewlens','doctor')
    if (-not $SkipBrowser) { Invoke-Checked $python @('-m','playwright','install','chromium') }

    if (-not $SkipDatabase) {
        Invoke-Checked $python @('-m','reviewlens','db','preflight')
        Invoke-Checked $python @('-m','reviewlens','db','preflight','--test')
        Invoke-Checked docker @('compose','--profile','test','config','--quiet')
        Invoke-Checked docker @('compose','--profile','test','up','-d','--wait','--wait-timeout',"$TimeoutSeconds",'postgres-test')
        Invoke-Checked $python @('scripts/migrate_local_db.py','--target','test')
        Invoke-Checked $python @('-m','reviewlens','db','smoke','--test')
        Invoke-Checked docker @('compose','up','-d','--wait','--wait-timeout',"$TimeoutSeconds",'postgres')
        $migration = @('scripts/migrate_local_db.py','--target','main')
        if ($MigrateExisting) { $migration += '--migrate-existing' }
        Invoke-Checked $python $migration
    }
    if (-not $SkipML) { & (Join-Path $Root 'scripts/setup_ml.ps1') -ModelArchive $ModelArchive }
    Invoke-Checked $python @('-m','reviewlens.ui.app','--smoke')
    Write-Host 'SETUP OK. Launch with .\.venv\Scripts\python.exe -m reviewlens.ui.app'
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment
    $env:PLAYWRIGHT_BROWSERS_PATH = $oldBrowsers
    Pop-Location
}
