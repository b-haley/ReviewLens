# ReviewLens scaffold. PowerShell 5.1 / 7.
[CmdletBinding()]
param([string]$Root = (Get-Location).Path)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$directories = @(
    '.github/workflows', '.vscode', 'config/marketplaces', 'migrations/versions',
    'src/reviewlens/domain/entities', 'src/reviewlens/application/dto',
    'src/reviewlens/application/ports', 'src/reviewlens/application/services',
    'src/reviewlens/marketplaces/common', 'src/reviewlens/marketplaces/wb',
    'src/reviewlens/marketplaces/ozon', 'src/reviewlens/marketplaces/synthetic',
    'src/reviewlens/storage/models', 'src/reviewlens/storage/repositories',
    'src/reviewlens/analysis/near_duplicates', 'src/reviewlens/analysis/semantic',
    'src/reviewlens/reporting/templates', 'src/reviewlens/ui/controllers',
    'src/reviewlens/ui/viewmodels', 'src/reviewlens/ui/workers',
    'src/reviewlens/ui/widgets', 'src/reviewlens/ui/views', 'src/reviewlens/ui/resources',
    'tests/unit', 'tests/integration', 'tests/contract', 'tests/regression',
    'tests/e2e', 'tests/factories', 'tests/fixtures', 'scripts',
    'var/logs/runs', 'var/models', 'var/reports', 'var/diagnostics',
    'var/browser', 'var/backups', 'var/tmp'
)
$files = @(
    '.env.example', 'pyproject.toml', 'compose.yaml.example', 'alembic.ini.example',
    '.github/workflows/ci.yml', '.vscode/settings.json.example', '.vscode/launch.json.example',
    'migrations/env.py', 'migrations/script.py.mako', 'tests/conftest.py',
    'scripts/setup.ps1', 'scripts/smoke_test.ps1', 'scripts/reset_test_db.ps1'
)
$configNames = @('app', 'database', 'cache', 'collection', 'grouping', 'analysis', 'scoring', 'models', 'logging', 'marketplaces/wb', 'marketplaces/ozon')
foreach ($name in $configNames) { $files += "config/$name.yaml.example" }
$modules = [ordered]@{
    '.'                        = '__main__ bootstrap'
    'config'                   = 'loader schemas hashing'
    'domain'                   = 'value_objects enums exceptions'
    'domain/entities'          = 'card variant product_group review job run snapshot analysis_result'
    'application/ports'        = 'marketplace repositories unit_of_work embeddings events'
    'application/services'     = 'job_service analysis_service result_query_service'
    'marketplaces/common'      = 'http_client browser_client rate_limiter pagination url_parser'
    'marketplaces/wb'          = 'adapter client parser schemas identity'
    'marketplaces/ozon'        = 'adapter client parser schemas identity'
    'marketplaces/synthetic'   = 'adapter'
    'collectors'               = 'discovery card_collector review_collector collection_plan'
    'normalization'            = 'cards variants reviews text timestamps'
    'grouping'                 = 'classifier resolver assignment validation'
    'storage'                  = 'database session unit_of_work locks'
    'cache'                    = 'policy keys checkpoints service'
    'analysis'                 = 'engine statistics temporal media authors features'
    'analysis/near_duplicates' = 'simhash minhash clustering'
    'analysis/semantic'        = 'model_loader embedding_service similarity clustering'
    'scoring'                  = 'normalization review_scorer group_scorer card_scorer confidence explanations'
    'orchestration'            = 'pipeline scheduler progress cancellation'
    'reporting'                = 'builder html_exporter csv_exporter json_exporter'
    'observability'            = 'logging metrics redaction'
    'cli'                      = 'app doctor database collect analyze jobs export'
    'ui'                       = 'app main_window'
}
foreach ($entry in $modules.GetEnumerator()) {
    $prefix = 'src/reviewlens'
    if ($entry.Key -ne '.') { $prefix += '/' + $entry.Key }
    $directories += $prefix
    foreach ($module in ($entry.Value -split ' ')) { $files += "$prefix/$module.py" }
}
# Add package markers, including intermediate Python package directories.
foreach ($dir in @($directories)) {
    if ($dir -like 'src/reviewlens*') {
        $p = $dir
        while ($p -like 'src/reviewlens*') {
            if ($p -notmatch '/(templates|resources)$') { $files += "$p/__init__.py" }
            $p = $p.Substring(0, $p.LastIndexOf('/'))
        }
    }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
function New-FileIfMissing([string]$RelativePath, [string]$Content = '') {
    $path = Join-Path $Root $RelativePath
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($path))
    if (-not (Test-Path -LiteralPath $path)) {
        $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew)
        try { $bytes = $utf8.GetBytes($Content); $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
        Write-Host "CREATED $RelativePath"
    }
    elseif (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Not a file: $path" }
}
[void][System.IO.Directory]::CreateDirectory($Root)
foreach ($dir in ($directories | Sort-Object -Unique)) { [void][System.IO.Directory]::CreateDirectory((Join-Path $Root $dir)) }
# Safety-critical files intentionally have content.
$ignore = @'
.env
.env.*
!.env.example
.venv/
var/
__pycache__/
*.pyc
.pytest_cache/
.mypy_cache/
.ruff_cache/
.coverage
htmlcov/
config/**/*.yaml
!config/**/*.yaml.example
compose.yaml
alembic.ini
.vscode/settings.json
.vscode/launch.json
*.dump
*.sql.gz
*.log
'@
New-FileIfMissing '.gitignore' ($ignore + "`n")
New-FileIfMissing '.python-version' "3.12`n"
foreach ($file in ($files | Sort-Object -Unique)) { New-FileIfMissing $file }
Write-Host "SCAFFOLD OK: $Root" -ForegroundColor Green
Write-Host 'uv.lock and .venv will be generated by install_dependencies.ps1.'
