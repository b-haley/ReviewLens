[CmdletBinding()]
param([ValidateRange(1024,65535)][int]$Port=8765, [switch]$Live, [switch]$Demo, [switch]$HttpOnly, [switch]$ShowBrowser=$true, [switch]$Desktop)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup_web.ps1 first.' }
if ($Demo -and ($Live -or $HttpOnly)) { throw '-Demo cannot be combined with -Live or -HttpOnly.' }
if ($PSBoundParameters.ContainsKey('ShowBrowser') -and $ShowBrowser -and ($Demo -or $HttpOnly)) { throw '-ShowBrowser requires browser mode.' }
$runLive = -not $Demo
$prevLive = $env:REVIEWLENS_WEB_LIVE
$prevHeadless = $env:REVIEWLENS_WEB_HEADLESS
$prevBrowser = $env:PLAYWRIGHT_BROWSERS_PATH
$prevVisible = $env:REVIEWLENS_WEB_VISIBLE
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:REVIEWLENS_WEB_LIVE = if ($runLive) { '1' } else { '0' }
    $env:REVIEWLENS_WEB_HEADLESS = if ($runLive -and -not $HttpOnly) { '1' } else { '0' }
    $env:REVIEWLENS_WEB_VISIBLE = if ($runLive -and -not $HttpOnly -and $ShowBrowser) { '1' } else { '0' }
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PSScriptRoot 'var/browser'
    if ($Desktop) {
        $desktopPython = Join-Path $PSScriptRoot '.venv/Scripts/pythonw.exe'
        if (-not (Test-Path -LiteralPath $desktopPython)) { throw 'Desktop launcher requires .venv/Scripts/pythonw.exe.' }
        Start-Process -FilePath $desktopPython -ArgumentList @('-m', 'reviewlens.ui.app') -WorkingDirectory $PSScriptRoot
    }
    Write-Host "Open http://127.0.0.1:$Port in your browser. Ctrl+C to stop."
    if ($runLive) { Write-Host 'Prepare PostgreSQL and ABSA first. Startup waits for warm resources. Run setup_web.ps1 -InstallBrowser if Chromium is missing.' }
    & $python -m reviewlens.presentation.web --port $Port
    if ($LASTEXITCODE -ne 0) { throw "Web server exited: $LASTEXITCODE" }
} finally {
    $env:REVIEWLENS_WEB_LIVE = $prevLive
    $env:REVIEWLENS_WEB_HEADLESS = $prevHeadless
    $env:PLAYWRIGHT_BROWSERS_PATH = $prevBrowser
    $env:REVIEWLENS_WEB_VISIBLE = $prevVisible
    Pop-Location
}
