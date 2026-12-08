# ReviewLens: start local development infrastructure (PowerShell 5.1 / 7).
[CmdletBinding()]
param(
    [string]$Root = $PSScriptRoot,
    [switch]$NoTestDb,
    [switch]$Smoke,
    [switch]$SkipMigrations,
    [switch]$MigrateExisting,
    [int]$TimeoutSeconds = 180
)
$ErrorActionPreference = 'Stop'
if ($MigrateExisting -and ($NoTestDb -or $SkipMigrations)) { throw 'Existing main migration requires test DB and migration checks.' }
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed (exit $LASTEXITCODE)." }
}
function Test-DockerReady {
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & docker info --format '{{.OSType}}' 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } finally { $ErrorActionPreference = $previous }
}
$Root = (Resolve-Path -LiteralPath $Root).Path
Set-Location -LiteralPath $Root
foreach ($file in @('pyproject.toml','compose.yaml','.env','src/reviewlens/cli/database.py','.venv/Scripts/python.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $file) -PathType Leaf)) { throw "Missing $file. Run scripts/setup.ps1 and prepare the local environment first." }
}
$python = Join-Path $Root '.venv/Scripts/python.exe'
foreach ($exe in @('docker','git')) { Get-Command $exe -ErrorAction Stop | Out-Null }
if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT) { throw 'Unset DOCKER_HOST and DOCKER_CONTEXT before running this local script.' }
$context = & docker context show
if ($LASTEXITCODE -ne 0 -or $context -notin @('default','desktop-linux')) { throw 'Select a local Docker Desktop context first.' }
Invoke-Checked $python @('-m','reviewlens','doctor')
Invoke-Checked $python @('-m','reviewlens','db','preflight')
if (-not $NoTestDb) { Invoke-Checked $python @('-m','reviewlens','db','preflight','--test') }
if (-not (Test-DockerReady)) {
    $desktop = Join-Path $env:ProgramFiles 'Docker/Docker/Docker Desktop.exe'
    if (-not (Test-Path -LiteralPath $desktop)) { throw 'Docker Desktop not found. Start it manually and retry.' }
    Start-Process -FilePath $desktop
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while (-not (Test-DockerReady)) {
        if ((Get-Date) -ge $deadline) { throw 'Docker Desktop readiness timeout.' }
        Start-Sleep -Seconds 3
    }
}
$os = & docker info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0 -or $os -ne 'linux') { throw 'Docker Desktop must use Linux containers.' }
Invoke-Checked 'docker' @('compose','version')
Invoke-Checked 'docker' @('compose','config','--quiet')
if ($NoTestDb) {
    Invoke-Checked 'docker' @('compose','up','-d','--wait','--wait-timeout',"$TimeoutSeconds",'postgres')
} else {
    Invoke-Checked 'docker' @('compose','--profile','test','up','-d','--wait','--wait-timeout',"$TimeoutSeconds",'postgres','postgres-test')
}
if (-not $SkipMigrations) {
    if (-not $NoTestDb) {
        Invoke-Checked $python @('scripts/migrate_local_db.py','--target','test')
        Invoke-Checked $python @('-m','reviewlens','db','smoke','--test')
    }
    if ($MigrateExisting -and $NoTestDb) { throw 'Upgrade existing main DB only after checking test DB; remove -NoTestDb.' }
    $migration = @('scripts/migrate_local_db.py','--target','main')
    if ($MigrateExisting) { $migration += '--migrate-existing' }
    Invoke-Checked $python $migration
    Invoke-Checked $python @('-m','reviewlens','db','smoke')
}
Invoke-Checked 'docker' @('compose','--profile','test','ps')
# Activation happens in this PowerShell session when invoked directly.
& (Join-Path $Root '.venv/Scripts/Activate.ps1')
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Root 'var/browser'
if ($Smoke) {
    Invoke-Checked $python @('-m','reviewlens','db','smoke')
    if (-not $NoTestDb) { Invoke-Checked $python @('-m','reviewlens','db','smoke','--test') }
}
Write-Host 'START OK: infrastructure ready.' -ForegroundColor Green
if ($SkipMigrations) { Write-Warning 'Migrations skipped by request.' } else { Write-Host 'Database migrations and smoke checks completed.' }
if (-not $NoTestDb) { Write-Host 'After test migrations: $env:REVIEWLENS_RUN_DB_TESTS="1"; python -m pytest tests/integration -q' }
