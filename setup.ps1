# ReviewLens developer setup for Windows, PowerShell 5.1 or later.
[CmdletBinding()]
param(
    [switch]$Preview,
    [switch]$SkipDatabase,
    [switch]$SkipBrowser,
    [switch]$SkipML,
    [switch]$WithSemantic,
    [switch]$MigrateExisting,
    [switch]$Verify,
    [switch]$RequireModel,
    [ValidateSet("offscreen", "windows")][string]$QtPlatform = "offscreen",
    [string]$ModelArchive,
    [ValidateRange(10, 600)][int]$TimeoutSeconds = 180
)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    $command = $Program + ' ' + ($Arguments -join ' ')
    Write-Host "[RUN] $command" -ForegroundColor Cyan
    $previousFault = $env:PYTHONFAULTHANDLER
    $previousBuffer = $env:PYTHONUNBUFFERED
    try {
        $env:PYTHONFAULTHANDLER = '1'
        $env:PYTHONUNBUFFERED = '1'
        & $Program @Arguments
        $code = $LASTEXITCODE
    } finally {
        $env:PYTHONFAULTHANDLER = $previousFault
        $env:PYTHONUNBUFFERED = $previousBuffer
    }
    if ($code -ne 0) {
        $hex = '0x{0:X8}' -f ([int32]$code)
        $message = "Command failed (exit $code / $hex): $command"
        if ($hex -eq '0xC0000005') {
            $message += '. Native access violation. Inspect the preceding faulthandler output and [RUN] line.'
        }
        throw $message
    }
    Write-Host "[OK] $command" -ForegroundColor Green
}

if ($SkipML -and $RequireModel) { throw 'Remove -SkipML when using -RequireModel.' }
if ($SkipML -and $ModelArchive) { throw 'Remove -SkipML to install the model archive.' }
if ($SkipDatabase -and $MigrateExisting) { throw 'Remove -SkipDatabase to apply migrations.' }
if ($Preview) {
    Write-Host 'Install locked dependencies in .venv, copy missing configuration and generate a new .env.'
    if (-not $SkipBrowser) { Write-Host 'Install Chromium in var/browser.' }
    if (-not $SkipDatabase) { Write-Host 'Start local PostgreSQL. Upgrade and verify test DB before upgrading a new main DB.' }
    if ($MigrateExisting) { Write-Host 'Upgrade a previously migrated main DB as requested.' }
    if (-not $SkipML) { Write-Host 'Install .venv-ml and verify the ABSA bundle if available.' }
    if ($Verify) { Write-Host 'Run Ruff, unit tests, database integration tests and ML tests when enabled.' }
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
$oldQt = $env:QT_QPA_PLATFORM
$oldDbTests = $env:REVIEWLENS_RUN_DB_TESTS
$oldBrowserTests = $env:REVIEWLENS_STAGE19_BROWSER_TEST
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
    $sync = @('sync','--locked','--python','3.12','--group','ui','--group','dev','--group','web')
    if ($WithSemantic) { $sync += @('--group','semantic') }
    Invoke-Checked uv $sync
    $python = Join-Path $Root '.venv/Scripts/python.exe'
    Invoke-Checked $python @('-c',"import sys, struct; print(sys.executable, sys.version, flush=True); assert sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8, 'Python 3.12 x64 required'")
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
        Invoke-Checked $python @('-m','reviewlens','db','smoke')
    }
    if (-not $SkipML) { & (Join-Path $Root 'scripts/setup_ml.ps1') -ModelArchive $ModelArchive -RequireModel:$RequireModel }
    $env:QT_QPA_PLATFORM = $QtPlatform
    Write-Host "[QT] Platform: $QtPlatform"
    Invoke-Checked $python @('-c',"import PySide6; print('PySide6', PySide6.__version__, flush=True); from PySide6.QtWidgets import QApplication, QWidget; from shiboken6 import delete; app = QApplication([]); print('QApplication OK', flush=True); widget = QWidget(); widget.close(); delete(widget); app.quit(); print('Qt minimal smoke OK', flush=True)")
    Invoke-Checked $python @('-m','reviewlens.ui.app','--smoke')
    if ($Verify) {
        $env:REVIEWLENS_STAGE19_BROWSER_TEST = '0'
        Invoke-Checked $python @('-m','ruff','check','src','tests','migrations','scripts','ml')
        Invoke-Checked $python @('-m','pytest','tests/unit','-q','-o','faulthandler_timeout=90')
        if (-not $SkipBrowser) {
            # Keep the real Chromium fixture separate from the native Qt test process.
            $env:REVIEWLENS_STAGE19_BROWSER_TEST = '1'
            Invoke-Checked $python @('-m','pytest','tests/unit/test_wb_incremental_collection.py::test_real_chromium_incremental_dom_and_adaptive_wait','-q','-o','faulthandler_timeout=90')
        }
        if (-not $SkipDatabase) {
            $env:REVIEWLENS_RUN_DB_TESTS = '1'
            Invoke-Checked $python @('-m','pytest','tests/integration','-q')
        }
        if (-not $SkipML) {
            Invoke-Checked (Join-Path $Root '.venv-ml/Scripts/python.exe') @('-m','pytest','ml/tests','-q')
        }
    }
    Write-Host 'SETUP OK. Launch with .\.venv\Scripts\python.exe -m reviewlens.ui.app'
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment
    $env:PLAYWRIGHT_BROWSERS_PATH = $oldBrowsers
    $env:QT_QPA_PLATFORM = $oldQt
    $env:REVIEWLENS_RUN_DB_TESTS = $oldDbTests
    $env:REVIEWLENS_STAGE19_BROWSER_TEST = $oldBrowserTests
    Pop-Location
}
