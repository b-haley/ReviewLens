# Prepare the separate CPU environment and optionally import the local ABSA archive.
[CmdletBinding()]
param([string]$ModelArchive)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if ($ModelArchive) { $ModelArchive = (Resolve-Path -LiteralPath $ModelArchive).Path }
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed (exit $LASTEXITCODE)." }
}
Push-Location -LiteralPath $Root
try {
    $core = Join-Path $Root '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $core -PathType Leaf)) { throw 'Run setup.ps1 -SkipML first.' }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv and reopen PowerShell.' }
    $python = Join-Path $Root '.venv-ml/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Invoke-Checked uv @('venv','--no-project','--python',$core,'.venv-ml')
    }
    Invoke-Checked uv @('pip','install','--python',$python,'--no-deps','--index-url','https://download.pytorch.org/whl/cpu','torch==2.11.0+cpu')
    Invoke-Checked uv @('pip','install','--python',$python,'--no-deps','--index-url','https://pypi.org/simple','-r','ml/requirements-windows-cpu.txt')
    Invoke-Checked uv @('pip','check','--python',$python)
    if (-not $ModelArchive -and (Test-Path -LiteralPath 'artifacts/wb-absa-v4.zip' -PathType Leaf)) {
        $ModelArchive = 'artifacts/wb-absa-v4.zip'
    }
    if ($ModelArchive -and -not (Test-Path -LiteralPath $ModelArchive -PathType Leaf)) { throw 'The ABSA archive was not found.' }
    $bundle = 'data/models/wb-absa-v4'
    if ($ModelArchive -and -not (Test-Path -LiteralPath $bundle)) {
        Invoke-Checked $python @('-m','ml.absa_archive','install',$ModelArchive,'--check-inference')
    } elseif (Test-Path -LiteralPath $bundle) {
        Invoke-Checked $python @('-m','ml.absa_archive','smoke',$bundle)
    } else {
        Invoke-Checked $python @('-c',"from ml.inference import load_bundle; import torch; assert torch.version.cuda is None; print('ML CPU runtime OK')")
        Write-Host 'ML environment ready. To install local weights, rerun with -ModelArchive path-to-archive.zip.'
    }
} finally { Pop-Location }
