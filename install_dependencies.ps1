# ReviewLens local dependencies. PowerShell 5.1 / 7.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$InstallBrowser
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
if (-not (Test-Path -LiteralPath (Join-Path $Root 'src/reviewlens/__init__.py') -PathType Leaf)) {
    throw 'Run from an existing ReviewLens checkout and specify the correct -Root.'
}
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv is missing. Install it with: winget install --id astral-sh.uv -e ; then reopen the terminal.'
}
$manifest = @'
[project]
name = "reviewlens"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
    "sqlalchemy[asyncio]>=2,<3",
    "psycopg[binary]>=3,<4",
    "alembic>=1,<2",
    "pgvector>=0.3,<1",
    "pydantic>=2,<3",
    "pydantic-settings>=2,<3",
    "pyyaml>=6,<7",
    "httpx>=0.27,<1",
    "playwright>=1,<2",
    "beautifulsoup4>=4,<5",
    "typer>=0.12,<1",
    "numpy>=1.26,<3",
    "pandas>=2,<4",
    "scipy>=1.12,<2",
    "datasketch>=1.6,<2",
    "scikit-learn>=1.4,<2",
    "jinja2>=3,<4",
]

[dependency-groups]
semantic = ["sentence-transformers>=3,<6", "torch>=2.5,<3"]
ui = ["pyside6>=6.7,<7", "matplotlib>=3.8,<4"]
dev = [
    "pytest>=8,<10", "pytest-asyncio>=0.24,<2", "respx>=0.21,<1",
    "ruff>=0.9,<1", "mypy>=1.10,<3", "types-pyyaml", "pandas-stubs",
]

[build-system]
requires = ["hatchling>=1.25,<2"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/reviewlens"]

[tool.uv.sources]
torch = [{ index = "pytorch-cpu", marker = "sys_platform == 'win32' or sys_platform == 'linux'" }]

[[tool.uv.index]]
name = "pytorch-cpu"
url = "https://download.pytorch.org/whl/cpu"
explicit = true

[tool.pytest.ini_options]
asyncio_mode = "auto"
addopts = "-m 'not live'"
markers = ["live: explicit live marketplace tests"]
testpaths = ["tests"]

[tool.ruff]
target-version = "py312"

[tool.mypy]
python_version = "3.12"
'@
Push-Location -LiteralPath $Root
try {
    $path = Join-Path $Root 'pyproject.toml'
    if (-not (Test-Path -LiteralPath $path) -or [string]::IsNullOrWhiteSpace([System.IO.File]::ReadAllText($path))) {
        [System.IO.File]::WriteAllText($path, $manifest + "`n", (New-Object System.Text.UTF8Encoding($false)))
        Write-Host 'Initialized pyproject.toml'
    } else { Write-Host 'Existing pyproject.toml preserved; its dependency groups and CPU index must match the architecture.' }
    $lock = Join-Path $Root 'uv.lock'
    if ((Test-Path -LiteralPath $lock -PathType Leaf) -and (Get-Item -LiteralPath $lock).Length -eq 0) { Remove-Item -LiteralPath $lock }
    $oldEnv = $env:UV_PROJECT_ENVIRONMENT
    $oldPython = $env:UV_PYTHON
    $oldBrowser = $env:PLAYWRIGHT_BROWSERS_PATH
    try {
        $env:UV_PROJECT_ENVIRONMENT = Join-Path $Root '.venv'
        $env:UV_PYTHON = '3.12'
        $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Root 'var/browser'
        Invoke-Checked 'uv' @('python','install','3.12')
        $syncArgs = @('sync','--python','3.12','--group','semantic','--group','ui','--group','dev')
        if (Test-Path -LiteralPath $lock -PathType Leaf) { $syncArgs += '--locked' }
        Invoke-Checked 'uv' $syncArgs
        $python = Join-Path $Root '.venv/Scripts/python.exe'
        if ($InstallBrowser) { Invoke-Checked $python @('-m','playwright','install','chromium') }
        Invoke-Checked $python @('-c','import sys, sqlalchemy, psycopg, pgvector, pydantic, httpx, playwright, bs4, typer, numpy, pandas, scipy, datasketch, sklearn, sentence_transformers, torch, PySide6, matplotlib, jinja2, pytest, respx; assert sys.version_info[:2] == (3, 12); assert torch.version.cuda is None and torch.version.hip is None, "Expected CPU PyTorch"; print("DEPENDENCIES OK; Python", sys.version.split()[0], "; torch", torch.__version__)')
        Invoke-Checked 'uv' @('pip','check','--python',$python)
        Write-Host "READY: $python" -ForegroundColor Green
    } finally {
        $env:UV_PROJECT_ENVIRONMENT = $oldEnv
        $env:UV_PYTHON = $oldPython
        $env:PLAYWRIGHT_BROWSERS_PATH = $oldBrowser
    }
} finally { Pop-Location }
