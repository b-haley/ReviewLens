# Package the existing local v4 model; do not download or publish private weights.
[CmdletBinding()]
param([string]$OutputPath, [switch]$CheckInference)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not $OutputPath) { $OutputPath = Join-Path $Root 'artifacts/wb-absa-v4.zip' }
$OutputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run setup.ps1 -SkipDatabase -SkipML first.' }
Push-Location -LiteralPath $Root
try {
    $bundle = 'data/models/wb-absa-v4'
    if (-not (Test-Path -LiteralPath $bundle -PathType Container)) { throw 'Local v4 weights are missing; cannot create a model archive.' }
    if ($CheckInference) {
        $mlPython = Join-Path $Root '.venv-ml/Scripts/python.exe'
        if (-not (Test-Path -LiteralPath $mlPython -PathType Leaf)) { throw 'Run scripts/setup_ml.ps1 first.' }
        & $mlPython -m ml.absa_archive smoke $bundle
        if ($LASTEXITCODE -ne 0) { throw 'Model inference failed.' }
    }
    if (-not (Test-Path -LiteralPath $OutputPath)) {
        & $python -m ml.absa_archive pack $bundle $OutputPath
        if ($LASTEXITCODE -ne 0) { throw 'Model archive packing failed.' }
    }
    & $python -m ml.absa_archive verify $OutputPath --bundle $bundle
    if ($LASTEXITCODE -ne 0) { throw 'Archive invalid or different from local model. Choose a new OutputPath.' }
    $hash = (Get-FileHash -LiteralPath $OutputPath -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$OutputPath.sha256", "$hash  $([IO.Path]::GetFileName($OutputPath))`n", (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "ABSA ARCHIVE VERIFIED: $OutputPath"
} finally { Pop-Location }
