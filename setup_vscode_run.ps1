[CmdletBinding()]
param(
    [string]$ProjectRoot = $PSScriptRoot,
    [switch]$Preview
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path
if (-not (Test-Path -LiteralPath (Join-Path $root 'pyproject.toml') -PathType Leaf) -or
    -not (Test-Path -LiteralPath (Join-Path $root 'src/reviewlens/ui/app.py') -PathType Leaf)) {
    throw 'ReviewLens project not found. Put this script in the project root or use -ProjectRoot.'
}

# VS Code permits JSON with comments and trailing commas. Preserve strings while removing them.
function ConvertFrom-Jsonc {
    param([string]$Content)
    $withoutComments = [regex]::Replace($Content, '"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/',
        [System.Text.RegularExpressions.MatchEvaluator]{ param($m)
            if ($m.Value.StartsWith('"')) { return $m.Value }
            return ' '
        })
    $json = [regex]::Replace($withoutComments, '"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',
        [System.Text.RegularExpressions.MatchEvaluator]{ param($m)
            if ($m.Value.StartsWith('"')) { return $m.Value }
            return ''
        })
    return (ConvertFrom-Json -InputObject $json -ErrorAction Stop)
}

$vscode = Join-Path $root '.vscode'
$launch = Join-Path $vscode 'launch.json'
$oldText = $null
if (Test-Path -LiteralPath $launch -PathType Leaf) {
    $oldText = [System.IO.File]::ReadAllText($launch)
    try { $data = ConvertFrom-Jsonc $oldText }
    catch { throw "Cannot parse existing launch.json; no changes made. $($_.Exception.Message)" }
    if ($null -eq $data -or $data -isnot [pscustomobject]) {
        throw 'Expected a JSON object in launch.json; no changes made.'
    }
    if ($data.PSObject.Properties['configurations'] -and $data.configurations -isnot [System.Array]) {
        throw 'Expected a configurations array in launch.json; no changes made.'
    }
} else {
    $data = [pscustomobject]@{ version = '0.2.0'; configurations = @() }
}

$name = 'ReviewLens: Run application'
$entry = [ordered]@{
    name = $name
    type = 'debugpy'
    request = 'launch'
    module = 'reviewlens.ui.app'
    python = '${workspaceFolder}/.venv/Scripts/python.exe'
    cwd = '${workspaceFolder}'
    console = 'integratedTerminal'
    justMyCode = $true
}
if (Test-Path -LiteralPath (Join-Path $root '.env') -PathType Leaf) {
    $entry['envFile'] = '${workspaceFolder}/.env'
}
$browserDir = Join-Path $root 'var/browser'
if (Test-Path -LiteralPath $browserDir -PathType Container) {
    $localChromium = @(Get-ChildItem -LiteralPath $browserDir -Directory -Filter 'chromium-*')
    if ($localChromium.Count -gt 0) {
        $entry['env'] = @{ PLAYWRIGHT_BROWSERS_PATH = '${workspaceFolder}/var/browser' }
    }
}

$others = @($data.configurations | Where-Object { $null -ne $_ -and $_.name -ne $name })
if ($data.PSObject.Properties['configurations']) {
    $data.configurations = @([pscustomobject]$entry) + $others
} else {
    $data | Add-Member -NotePropertyName configurations -NotePropertyValue (@([pscustomobject]$entry) + $others)
}
if (-not $data.PSObject.Properties['version']) {
    $data | Add-Member -NotePropertyName version -NotePropertyValue '0.2.0'
}
$newText = ($data | ConvertTo-Json -Depth 100) + [Environment]::NewLine
if ($Preview) {
    Write-Host "PREVIEW: $launch"
    Write-Output $newText
    return
}

if ($oldText -ceq $newText) {
    Write-Host 'UNCHANGED .vscode/launch.json'
} else {
    if ($null -ne $oldText) {
        $backupDir = Join-Path $root ('var/backups/vscode-run-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
        Copy-Item -LiteralPath $launch -Destination (Join-Path $backupDir 'launch.json')
        Write-Host "BACKUP $backupDir"
    }
    New-Item -ItemType Directory -Path $vscode -Force | Out-Null
    [System.IO.File]::WriteAllText($launch, $newText, [System.Text.UTF8Encoding]::new($false))
    Write-Host 'READY .vscode/launch.json'
}

$python = Join-Path $root '.venv/Scripts/python.exe'
if (Test-Path -LiteralPath $python -PathType Leaf) {
    & $python --version
    & $python -c 'import reviewlens; print(reviewlens.__file__)'
    if ($LASTEXITCODE -ne 0) {
        Write-Warning 'ReviewLens import failed. Repair the project environment before launching.'
    }
} else {
    Write-Warning 'Project Python not found. Run uv sync before launching.'
}
Write-Host 'Open the project folder in VS Code. Press Ctrl+Shift+D, select ReviewLens: Run application, then click the green arrow or press F5.'
Write-Host 'Python and Python Debugger extensions are required. Start PostgreSQL separately when using live data.'
