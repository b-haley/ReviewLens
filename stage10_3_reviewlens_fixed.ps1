# ReviewLens stage 10.3: lint correction, direct WB feedback route, and cached recovery.
# No live calls, no database migrations, no automatic bypass of server restrictions.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$Preview,
    [switch]$SkipChecks
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Local .venv missing.' }
& $python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'ReviewLens requires Python 3.12 in the project .venv.' }
$previewFlag = if ($Preview) { '1' } else { '0' }
$installer = @'
import ast
import shutil
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(sys.argv[1]).resolve()
PREVIEW = sys.argv[2] == '1'
changes = {}

def read(name):
    p = ROOT / name
    if not p.is_file():
        raise SystemExit(f'Missing file: {name}')
    return changes.get(name, p.read_text(encoding='utf-8-sig'))

def replace(name, old, new):
    content = read(name)
    if new in content:
        return
    if content.count(old) != 1:
        raise SystemExit(f'Conflict: {name}; expected exactly one matching code block (found {content.count(old)})\nExpected:\n{old[:500]}')
    changes[name] = content.replace(old, new, 1)

# Correct only broad catch boundaries and rethrows introduced by stage 10.2.
for name in ('src/reviewlens/cli/live.py', 'src/reviewlens/ui/app.py',
             'src/reviewlens/marketplaces/live/service.py', 'src/reviewlens/marketplaces/live/transport.py'):
    original = read(name)
    lines = original.splitlines(keepends=True)
    for node in ast.walk(ast.parse(original)):
        if not isinstance(node, ast.ExceptHandler) or not isinstance(node.type, ast.Name) or node.type.id != 'Exception':
            continue
        line = lines[node.lineno-1]
        if 'except Exception as exc:' not in line:
            continue
        reraises = bool(node.body and isinstance(node.body[-1], ast.Raise) and node.body[-1].exc is None)
        if reraises and '# noqa: BLE001' in line:
            lines[node.lineno-1] = line.split('# noqa: BLE001', 1)[0].rstrip() + '\n'
        elif not reraises and name in ('src/reviewlens/cli/live.py', 'src/reviewlens/ui/app.py') and '# noqa:' not in line:
            lines[node.lineno-1] = line.rstrip() + '  # noqa: BLE001 -- application boundary\n'
    updated = ''.join(lines)
    if updated != original:
        changes[name] = updated

name = 'src/reviewlens/marketplaces/live/source.py'
replace(name, '''            hint = wb_feedback_path(path, sku)
            if self.cfg.source_mode == "browser":
''', '''            hint = wb_feedback_path(path, sku)
            # A supplied feedback URL is an independent public-page route, chosen
            # before any HTTP API request. It is not proof of pool membership.
            if hint is not None and self.cfg.browser_enabled and self.cfg.source_mode in ("auto", "browser"):
                self.t.trace("direct_feedback_route", sku=sku)
                self.transports.clear()
                return Product(marketplace=self.market, sku=sku, title=f"Wildberries {sku}",
                               path=product_path(self.market, sku), feedback_path=hint)
            if self.cfg.source_mode == "browser":
''')
replace(name, '''        if self.market == Marketplace.WB:
            if self.cfg.source_mode == "browser":
                hint = wb_feedback_path(product.feedback_path or "", product.sku)
''', '''        if self.market == Marketplace.WB:
            direct = product.feedback_path is not None
            if self.cfg.source_mode == "browser" or (direct and self.cfg.browser_enabled and self.cfg.source_mode == "auto"):
                hint = wb_feedback_path(product.feedback_path or "", product.sku)
''')
name = 'src/reviewlens/marketplaces/live/service.py'
# Import sorting may wrap this statement; use its AST rather than exact text.
content = read(name)
imports = [node for node in ast.parse(content).body
           if isinstance(node, ast.ImportFrom)
           and node.module == 'reviewlens.marketplaces.live.contracts'
           and node.level == 0]
if len(imports) != 1:
    raise SystemExit(f'Conflict: {name}; expected a single contracts import, found {len(imports)}')
node = imports[0]
if not any(alias.name == 'AccessDenied' and alias.asname is None for alias in node.names):
    if any(alias.name == 'AccessDenied' or alias.name == '*' for alias in node.names):
        raise SystemExit(f'Conflict: {name}; unexpected alias or wildcard in contracts import')
    aliases = ['AccessDenied'] + [alias.name + (f' as {alias.asname}' if alias.asname else '') for alias in node.names]
    lines = content.splitlines(keepends=True)
    original_import = ''.join(lines[node.lineno-1:node.end_lineno])
    if '#' in original_import:
        raise SystemExit(f'Conflict: {name}; contracts import contains comments, inspect manually')
    lines[node.lineno-1:node.end_lineno] = [
        'from reviewlens.marketplaces.live.contracts import (\n'
        + ''.join(f'    {alias},\n' for alias in aliases) + ')\n'
    ]
    changes[name] = ''.join(lines)
replace(name, '''async def discover_live(root, market, value, limit, settings, progress, challenge_budget=None, source_mode=None):
''', '''def recover_cached_batch(root, market, sku, review_limit, source_key):
    """Use a previously saved same-SKU sample, never a new network request."""
    adapter = TypeAdapter(Batch)
    candidates = []
    for mode in ("auto", "http", "browser"):
        key = source_key | {"source_mode": mode}
        path = cache_path(root, "reviews", [market.value, sku, review_limit, key])
        batch = cached(path, adapter, 0, True)
        if (batch is not None and batch.product.marketplace == market and batch.product.sku == sku
                and batch.reviews and all(review.sku == sku for review in batch.reviews)):
            candidates.append(batch)
    if not candidates:
        return None
    batch = max(candidates, key=lambda item: item.collected_at)
    return batch.model_copy(update={"exhausted": False, "stop_reason": "access_denied_cached",
                                    "transport": f"cache:{batch.transport}"})


async def discover_live(root, market, value, limit, settings, progress, challenge_budget=None, source_mode=None):
''')
replace(name, '''        if products is None:
            if offline:
                raise LiveError("Offline: нет сохранённой выдачи для этого запроса")
            progress("Поиск товаров…")
            products = await source.discover(sku, value, request.card_limit, pages)
            write_cache(discovery_path, product_adapter.dump_json(products).decode())
''', '''        recovered = None
        if products is None:
            if offline:
                raise LiveError("Offline: нет сохранённой выдачи для этого запроса")
            progress("Поиск товаров…")
            try:
                products = await source.discover(sku, value, request.card_limit, pages)
            except AccessDenied as exc:
                if sku is None:
                    raise
                recovered = recover_cached_batch(root, market, sku, request.review_limit, source_key)
                if recovered is None:
                    raise
                products = (recovered.product,)
                errors.append(f"SKU {sku}: {exc}; использована сохранённая выборка")
                transport.trace("access_denied_cache_recovered", sku=sku, count=len(recovered.reviews))
            else:
                write_cache(discovery_path, product_adapter.dump_json(products).decode())
''')
replace(name, '''            batch = cached(path, adapter, settings.cache.reviews_ttl_hours, offline) if use_cache else None
''', '''            batch = recovered if recovered is not None else (
                cached(path, adapter, settings.cache.reviews_ttl_hours, offline) if use_cache else None)
''')
replace(name, '''            if batch is not None and not offline and batch.stop_reason not in ("requested_limit", "source_coverage_unknown"):
''', '''            if recovered is None and batch is not None and not offline and batch.stop_reason not in ("requested_limit", "source_coverage_unknown"):
''')
replace(name, '''                    # No other requests after any access denial, rate limit or uncertain source failure.
                    break
''', '''                    # On a denial, use only a previously saved sample for this SKU.
                    # No new requests are sent after the refusal.
                    if isinstance(exc, AccessDenied):
                        batch = recover_cached_batch(root, market, product.sku, request.review_limit, source_key)
                        if batch is not None:
                            errors[-1] += "; использована сохранённая выборка"
                            transport.trace("access_denied_cache_recovered", sku=product.sku, count=len(batch.reviews))
                    if batch is None:
                        break
''')
replace(name, '''            if batch.stop_reason in ("AccessDenied", "RateLimited", "TemporaryFailure", "ContractError"):
''', '''            if batch.stop_reason == "access_denied_cached":
                break
            if batch.stop_reason in ("AccessDenied", "RateLimited", "TemporaryFailure", "ContractError"):
''')
# Fix closure only on older unpatched versions; preserve existing correct signature.
text = read(name)
if 'async def save(current):\n' in text:
    replace(name, '''                    async def save(current):
                        # Commit before publishing a cache entry. Keep previous successful pages on failure.
                        await save_batch(root, current, settings.app.normalization_version)
                        write_cache(path, current.model_dump_json())
''', '''                    async def save(current, cache_path: Path = path):
                        # Commit before publishing a cache entry. Keep previous successful pages on failure.
                        await save_batch(root, current, settings.app.normalization_version)
                        write_cache(cache_path, current.model_dump_json())
''')
name = 'tests/unit/test_live_transport_modes.py'
replace(name, '''        assert urls == ["https://www.wildberries.ru/catalog/42/detail.aspx",
                        "https://www.wildberries.ru/catalog/42/feedbacks?imtId=10"]
''', '''        assert product.pool is None  # The URL is not proof of pool membership.
        assert urls == ["https://www.wildberries.ru/catalog/42/feedbacks?imtId=10"]
''')
# A separate test checks cache recovery on denial without real HTTP or DB.
name = 'tests/unit/test_live_recovery.py'
new = '''"""Offline regression tests for direct review routes and cached recovery."""
from datetime import UTC, datetime
from pathlib import Path

import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import AccessDenied
from reviewlens.marketplaces.live.source import Storefront
from reviewlens.marketplaces.live.transport import LiveConfig, Transport
from reviewlens.ui.service import AnalysisRequest, analyze_request


@pytest.mark.asyncio
async def test_auto_direct_review_url(config_root: Path):
    cfg = LiveConfig.load(config_root).model_copy(update={"source_mode": "auto"})
    transport = Transport(cfg, Marketplace.WB, lambda _: None)
    urls = []

    async def no_http(*args):
        pytest.fail("direct feedback URL must not request the metadata API")

    async def browser(url, match, **kwargs):
        urls.append(url)
        return {"feedbacks": [{"id": "r", "nmId": 42, "productValuation": 5,
                               "createdDate": "2026-01-01T10:00:00Z"}]}

    transport.get = no_http
    transport.browser = browser
    try:
        source = Storefront(transport)
        product = await source.detail(42, "/catalog/42/feedbacks?imtId=10")
        assert product.pool is None
        assert len((await source.page(product, None)).reviews) == 1
        assert urls == ["https://www.wildberries.ru/catalog/42/feedbacks?imtId=10"]
    finally:
        await transport.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_at", ["detail", "reviews"])
async def test_denial_recovers_existing_cache_without_retry(monkeypatch, config_root: Path, fail_at):
    calls = []
    async def get(self, url, params=None):
        calls.append(url)
        if "detail" in url:
            return {"products": [{"id": 42, "root": 10, "name": "Товар"}]}
        return {"feedbacks": [{"id": "r", "nmId": 42, "productValuation": 5,
                               "createdDate": datetime.now(UTC).isoformat()}]}
    async def save(root, batch, version):
        return None
    monkeypatch.setattr(Transport, "get", get)
    monkeypatch.setattr("reviewlens.marketplaces.live.service.save_batch", save)
    settings = load_settings(config_root)
    request = AnalysisRequest(Marketplace.WB, "42", False, 1, 200, live=True, source_mode="http")
    first = await analyze_request(config_root, request, settings=settings)
    assert first.cards[0].reviews == 1
    assert len(calls) == 2
    async def forbidden(self, url, params=None):
        if fail_at == "reviews" and "detail" in url:
            return await get(self, url, params)
        calls.append(url)
        raise AccessDenied("HTTP 403")
    monkeypatch.setattr(Transport, "get", forbidden)
    request = AnalysisRequest(Marketplace.WB, "42", False, 1, 200, live=True, source_mode="auto")
    result = await analyze_request(config_root, request, settings=settings)
    assert result.partial and "403" in result.warning
    assert result.cards[0].reviews == 1
    assert result.cards[0].stop_reason == "access_denied_cached"
    assert result.cards[0].source.startswith("cache:")
    assert len(calls) == (3 if fail_at == "detail" else 4)
'''
p = ROOT / name
if p.exists():
    if ast.dump(ast.parse(read(name))) != ast.dump(ast.parse(new)):
        raise SystemExit(f'Conflict: {name}; existing test differs')
else:
    changes[name] = new

for name, text in changes.items():
    ast.parse(text, filename=name)
    print(('WILL UPDATE ' if (ROOT/name).exists() else 'WILL CREATE ') + name)
if PREVIEW:
    print('PREVIEW ONLY'); sys.exit(0)
if changes:
    backup = ROOT / 'var/backups' / ('stage10_3-' + uuid4().hex)
    for name in changes:
        p = ROOT / name
        if p.exists():
            dest = backup / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
    print(f'BACKUP {backup}')
    for name, text in changes.items():
        p = ROOT / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8', newline='\n')
        print(f'WRITTEN {name}')
print(f'STAGE 10.3 FILES READY ({len(changes)} written)')

'@
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ('reviewlens-stage103-' + [guid]::NewGuid().ToString('N') + '.py')
try {
    [System.IO.File]::WriteAllText($temp, $installer, [System.Text.UTF8Encoding]::new($false))
    & $python $temp $Root $previewFlag
    if ($LASTEXITCODE -ne 0) { throw 'Installer stopped; check output.' }
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
}
if ($Preview -or $SkipChecks) { return }
Push-Location -LiteralPath $Root
try {
    & $python -m ruff check src/reviewlens/cli/live.py src/reviewlens/ui/app.py src/reviewlens/marketplaces/live/service.py src/reviewlens/marketplaces/live/source.py src/reviewlens/marketplaces/live/transport.py tests/unit/test_live_transport_modes.py tests/unit/test_live_recovery.py --select I001 --fix
    if ($LASTEXITCODE -ne 0) { throw 'Import check failed; files preserved.' }
    & $python -m ruff check src tests migrations
    if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed; files preserved.' }
} finally { Pop-Location }
