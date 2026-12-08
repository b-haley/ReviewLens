# Verify the current tracked working tree in an isolated Windows checkout.
[CmdletBinding()]
param([switch]$SkipDatabase, [switch]$SkipML, [switch]$SkipBrowser, [string]$ModelArchive,
      [switch]$KeepCopy, [ValidateSet("offscreen", "windows")][string]$QtPlatform = "offscreen")
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if ($env:OS -ne 'Windows_NT') { throw 'Windows verification requires Windows.' }
if ($SkipML -and $ModelArchive) { throw 'Remove -SkipML to test the model.' }
if ($ModelArchive) { $ModelArchive = (Resolve-Path -LiteralPath $ModelArchive).Path }
Get-Command uv -ErrorAction Stop | Out-Null
Get-Command git -ErrorAction Stop | Out-Null
if (-not $SkipDatabase) {
    Get-Command docker -ErrorAction Stop | Out-Null
    if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT) { throw 'Use local Docker Desktop without context overrides.' }
    $context = & docker context show
    if ($LASTEXITCODE -ne 0 -or $context -notin @('default','desktop-linux')) { throw 'Select local Docker Desktop.' }
    $os = & docker info --format '{{.OSType}}'
    if ($LASTEXITCODE -ne 0 -or $os -ne 'linux') { throw 'Start Docker Desktop with Linux containers.' }
}
function Get-FreePort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    try { $listener.Start(); return $listener.LocalEndpoint.Port } finally { $listener.Stop() }
}
$id = [Guid]::NewGuid().ToString('N')
$destination = Join-Path ([System.IO.Path]::GetTempPath()) "reviewlens-clean-$id"
$project = "rlclean$id"
$saved = @{}
# Do not inherit machine-specific database settings or Compose/Python overrides.
foreach ($entry in @(Get-ChildItem Env:)) {
    if ($entry.Name -match '^(REVIEWLENS_|COMPOSE_|UV_PROJECT_ENVIRONMENT$|VIRTUAL_ENV$|PYTHONPATH$|PYTHONHOME$|PLAYWRIGHT_BROWSERS_PATH$)') {
        $saved[$entry.Name] = $entry.Value
        Remove-Item -LiteralPath ("Env:" + $entry.Name)
    }
}
$env:COMPOSE_PROJECT_NAME = $project
$success = $false
$cleanupOk = $true
Push-Location -LiteralPath $Root
try {
    $argsCopy = @('run','--no-project','--python','3.12','python','-m','scripts.clean_install_source',$destination)
    if (-not $SkipDatabase) {
        $mainPort = Get-FreePort
        do { $testPort = Get-FreePort } while ($testPort -eq $mainPort)
        $argsCopy += @('--ports',"$mainPort","$testPort")
    }
    & uv @argsCopy
    if ($LASTEXITCODE -ne 0) { throw 'Could not create clean copy.' }
    Push-Location -LiteralPath $destination
    try {
        & .\setup.ps1 -SkipDatabase:$SkipDatabase -SkipML:$SkipML -SkipBrowser:$SkipBrowser -ModelArchive $ModelArchive -QtPlatform $QtPlatform -Verify
        $hash = (Get-FileHash -LiteralPath '.env' -Algorithm SHA256).Hash
        & .\setup.ps1 -SkipDatabase:$SkipDatabase -SkipML -SkipBrowser -QtPlatform $QtPlatform
        if ((Get-FileHash -LiteralPath '.env' -Algorithm SHA256).Hash -ne $hash) { throw 'Repeated setup changed credentials.' }
        $success = $true
        Write-Host "CLEAN INSTALL VERIFIED: $destination" -ForegroundColor Green
    } finally { Pop-Location }
} finally {
    if (-not $SkipDatabase -and (Test-Path -LiteralPath (Join-Path $destination 'compose.yaml'))) {
        Push-Location -LiteralPath $destination
        try {
            # Only the randomly named verification project is deleted; never the developer DB.
            & docker compose -p $project --profile test down --volumes --remove-orphans
            if ($LASTEXITCODE -ne 0) { $cleanupOk = $false; Write-Warning "Cleanup failed for isolated Compose project $project" }
        } finally { Pop-Location }
    }
    Remove-Item Env:COMPOSE_PROJECT_NAME -ErrorAction SilentlyContinue
    foreach ($name in $saved.Keys) { Set-Item -LiteralPath ("Env:" + $name) -Value $saved[$name] }
    Pop-Location
    if ($success -and $cleanupOk -and -not $KeepCopy) {
        Remove-Item -LiteralPath $destination -Recurse -Force
    } elseif (Test-Path -LiteralPath $destination) { Write-Warning "Verification copy retained: $destination" }
}
if (-not $cleanupOk) { throw 'Isolated Compose cleanup failed.' }
