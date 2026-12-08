# Prepare the separate CPU environment and optionally import the local ABSA archive.
[CmdletBinding()]
param([string]$ModelArchive, [switch]$RequireModel)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if ($ModelArchive) { $ModelArchive = (Resolve-Path -LiteralPath $ModelArchive).Path }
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
Push-Location -LiteralPath $Root
try {
    $core = Join-Path $Root '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $core -PathType Leaf)) { throw 'Run setup.ps1 -SkipML first.' }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv and reopen PowerShell.' }
    $python = Join-Path $Root '.venv-ml/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Invoke-Checked uv @('venv','--no-project','--python',$core,'.venv-ml')
    }
    Invoke-Checked $python @('-c',"import sys, struct; assert sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8, 'Python 3.12 x64 required'")
    Invoke-Checked uv @('pip','install','--python',$python,'--no-deps','--index-url','https://download.pytorch.org/whl/cpu','torch==2.11.0+cpu')
    Invoke-Checked uv @('pip','install','--python',$python,'--no-deps','--index-url','https://pypi.org/simple','-r','ml/requirements-windows-cpu.txt')
    Invoke-Checked uv @('pip','check','--python',$python)
    if (-not $ModelArchive -and (Test-Path -LiteralPath 'artifacts/wb-absa-v4.zip' -PathType Leaf)) {
        $ModelArchive = 'artifacts/wb-absa-v4.zip'
    }
    if ($ModelArchive -and -not (Test-Path -LiteralPath $ModelArchive -PathType Leaf)) { throw 'The ABSA archive was not found.' }
    $bundle = 'data/models/wb-absa-v4'
    if ($RequireModel -and -not $ModelArchive -and -not (Test-Path -LiteralPath $bundle -PathType Container)) {
        throw 'ABSA model required but not found. Provide -ModelArchive.'
    }
    Invoke-Checked $python @('-c',"import torch; from ml.inference import load_bundle; assert torch.version.cuda is None; print('ML CPU runtime OK')")
    if ($ModelArchive -and -not (Test-Path -LiteralPath $bundle)) {
        Invoke-Checked $python @('-m','ml.absa_archive','install',$ModelArchive,'--check-inference')
    } elseif (Test-Path -LiteralPath $bundle) {
        if ($ModelArchive) {
            Invoke-Checked $python @('-m','ml.absa_archive','verify',$ModelArchive,'--bundle',$bundle)
        }
        Invoke-Checked $python @('-m','ml.absa_archive','smoke',$bundle)
    } else {
        Write-Warning 'ML environment ready. To install local weights, rerun with -ModelArchive path-to-archive.zip.'
    }
} finally { Pop-Location }
