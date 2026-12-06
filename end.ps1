# ReviewLens: save development changes and stop local infrastructure.
[CmdletBinding()]
param(
    [string]$Root = $PSScriptRoot,
    [string]$Message,
    [switch]$NoGit,
    [switch]$NoPush,
    [switch]$KeepDockerDesktop,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    if ($Exe -eq 'git') { & git --no-pager @Arguments } else { & $Exe @Arguments }
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed (exit $LASTEXITCODE)." }
}
function Get-GitPaths {
    param([string[]]$Arguments)
    $output = & git -c core.quotepath=false @Arguments
    if ($LASTEXITCODE -ne 0) { throw 'Cannot enumerate Git paths.' }
    return $output
}
function Assert-SafePaths {
    param([string[]]$Paths)
    foreach ($path in $Paths) {
        if (-not $path) { continue }
        $p = $path.Replace('\','/')
        # Only template environment files are allowed, anywhere in the tree.
        if (($p -match '(^|/)\.env($|\.)' -and $p -notmatch '\.example$') -or
            $p -match '(^|/)(var|\.venv|__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|htmlcov)(/|$)' -or
            $p -match '^config/.*\.(yaml|yml|json)$' -or
            $p -match '^(compose\.ya?ml|\.vscode/(settings|launch)\.json)$' -or
            $p -match '\.(pem|key|pfx|p12|dump|log|pyc|sqlite|sqlite3|db|sql\.gz)$') {
            throw "Protected path detected: $path. Fix Git tracking/ignore rules before committing."
        }
    }
}
$Root = (Resolve-Path -LiteralPath $Root).Path
Set-Location -LiteralPath $Root
if (-not (Test-Path -LiteralPath 'compose.yaml' -PathType Leaf) -or -not (Test-Path -LiteralPath 'src/reviewlens' -PathType Container)) { throw 'Run from the ReviewLens project root.' }
Get-Command docker -ErrorAction Stop | Out-Null
if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT) { throw 'Unset DOCKER_HOST and DOCKER_CONTEXT before running this local script.' }
$context = & docker context show
if ($LASTEXITCODE -ne 0 -or $context -notin @('default','desktop-linux')) { throw 'Select a local Docker Desktop context first.' }
$gitFailure = $null
try {
    if (-not $NoGit) {
        Get-Command git -ErrorAction Stop | Out-Null
        $top = & git rev-parse --show-toplevel
        if ($LASTEXITCODE -ne 0 -or (Resolve-Path -LiteralPath $top).Path -ne $Root) { throw 'ReviewLens must be the Git repository root.' }
        $branch = & git symbolic-ref --quiet --short HEAD
        if ($LASTEXITCODE -ne 0 -or -not $branch) { throw 'Detached HEAD: select a branch first.' }
        # Existing ignored tracked files must be reviewed before staging.
        $ignoredTracked = @(Get-GitPaths @('ls-files','-ci','--exclude-standard') | Where-Object { Test-Path -LiteralPath $_ })
        if ($ignoredTracked.Count -gt 0) { throw ('Ignored tracked paths must be reviewed: ' + ($ignoredTracked -join ', ')) }
        $candidatePaths = @(Get-GitPaths @('ls-files','--cached','--others','--exclude-standard') | Where-Object { Test-Path -LiteralPath $_ })
        Assert-SafePaths $candidatePaths
        $status = @(Get-GitPaths @('status','--porcelain'))
        if ($status.Count -gt 0) {
            Invoke-Checked 'git' @('status','--short')
            if (-not $Yes) {
                if ((Read-Host 'Stage and commit these changes? [y/N]') -ne 'y') { throw 'Git operation cancelled.' }
            }
            if ([string]::IsNullOrWhiteSpace($Message)) { $Message = Read-Host 'Commit message' }
            if ([string]::IsNullOrWhiteSpace($Message)) { throw 'Commit message must not be empty.' }
            Invoke-Checked 'git' @('add','-A')
            Assert-SafePaths @(Get-GitPaths @('diff','--cached','--name-only','--diff-filter=ACMRT'))
            Invoke-Checked 'git' @('diff','--cached','--check')
            Invoke-Checked 'git' @('diff','--cached','--stat')
            & git diff --cached --quiet
            if ($LASTEXITCODE -eq 1) { Invoke-Checked 'git' @('commit','-m',$Message) }
            elseif ($LASTEXITCODE -ne 0) { throw 'Cannot inspect staged changes.' }
        } else { Write-Host 'No changes to commit.' }
        if (-not $NoPush) {
            # Push the current branch, never force. Also retries a previously unpushed commit.
            Invoke-Checked 'git' @('push','--set-upstream','origin',"HEAD:refs/heads/$branch")
        }
    }
} catch {
    $gitFailure = $_
    Write-Warning 'Git operation did not complete. Local changes/commits are retained.'
} finally {
    # Stop only this Compose project, retain containers and all volumes.
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & docker info --format '{{.OSType}}' 2>$null | Out-Null
        $ready = ($LASTEXITCODE -eq 0)
    } finally { $ErrorActionPreference = $previous }
    if ($ready) {
        Invoke-Checked 'docker' @('compose','--profile','test','stop')
        if (-not $KeepDockerDesktop) {
            $running = @(& docker ps -q)
            if ($LASTEXITCODE -ne 0) { throw 'Cannot verify other running containers.' }
            if ($running.Count -gt 0) { Write-Warning 'Docker Desktop left running: other containers are active.' }
            else {
                # Feature detection: older Desktop releases may lack the desktop CLI.
                $previous = $ErrorActionPreference
                try {
                    $ErrorActionPreference = 'Continue'
                    & docker desktop stop --help 2>$null | Out-Null
                    $supported = ($LASTEXITCODE -eq 0)
                } finally { $ErrorActionPreference = $previous }
                if ($supported) { Invoke-Checked 'docker' @('desktop','stop') }
                else { Write-Warning 'Docker Desktop CLI stop unavailable. Quit Docker Desktop from its tray menu.' }
            }
        }
    } else { Write-Warning 'Docker daemon not reachable; container shutdown could not be verified.' }
}
if ($gitFailure) { throw $gitFailure }
Write-Host 'END OK: requested Git operation finished; see Docker status above.' -ForegroundColor Green
