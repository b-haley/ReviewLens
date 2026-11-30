# ReviewLens stage 10.4: passive HTTP 498 diagnostics.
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
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(sys.argv[1]).resolve()
PREVIEW = sys.argv[2] == '1'
REL = 'src/reviewlens/marketplaces/live/transport.py'
TEST = 'tests/unit/test_live_498.py'
MARK = '# ReviewLens 10.4: rejected-page diagnostics'
path = ROOT / REL
original = path.read_text(encoding='utf-8-sig')
text = original
changes = {}

def replace(old, new):
    global text
    if text.count(old) != 1:
        raise SystemExit(f'Conflict: {REL}; expected one match, got {text.count(old)}\n{old[:400]}')
    text = text.replace(old, new, 1)

if MARK not in text:
    # Do not retry or fall back on the non-standard rejection status.
    replace('if status in (401, 403, 407, 451) or 300 <= status < 400:',
            'if status in (401, 403, 407, 451, 498) or 300 <= status < 400:')
    replace('if response.status_code in (401, 403, 407, 451) or 300 <= response.status_code < 400:',
            'if response.status_code in (401, 403, 407, 451, 498) or 300 <= response.status_code < 400:')
    replace('response.status in (401, 403, 429, 451)', 'response.status in (401, 403, 429, 451, 498)')
    replace('response.status in (401, 403, 451)\n', 'response.status in (401, 403, 451, 498)\n')
    replace('if response.status in (401, 403, 451):', 'if response.status in (401, 403, 451, 498):')
    replace('    async def browser(self, page_url:', '''    async def diagnose_rejected_page(self, page, seconds: float) -> None:
        """Keep the existing page visible briefly; do not navigate or extract reviews."""
        from playwright.async_api import Error as PlaywrightError

        deadline = time.monotonic() + max(0.0, min(seconds, 20.0))
        previous = None
        self.trace("rejected_page_diagnostics_started", hold_seconds=min(seconds, 20.0))
        self.progress("HTTP 498: сбор остановлен. Окно оставлено для диагностики, до 20 секунд.")
        try:
            if not page.is_closed():
                await asyncio.wait_for(page.bring_to_front(), timeout=2)
            while not page.is_closed():
                if not allowed_url(page.url, self.market):
                    self.trace("rejected_page_left_site", url=safe_url(page.url))
                    break
                # Record only coarse indicators, never the title, body, tokens or HTML.
                state = await asyncio.wait_for(page.evaluate("""() => {
                    const title = (document.title || '').toLowerCase();
                    const body = document.body;
                    const text = (body?.innerText || '').slice(0, 4000).toLowerCase();
                    const captcha = /captcha|капча|введите код с картинки|подтвердите, что вы человек|verify you are human/.test(title + ' ' + text);
                    const denied = /access denied|forbidden|доступ ограничен|подозрительн|заблокирован/.test(title + ' ' + text);
                    const frame = [...document.querySelectorAll('iframe')].some(f =>
                        /captcha/i.test(f.getAttribute('src') || '') && f.getClientRects().length > 0);
                    return {ready_state: document.readyState, title_present: !!title,
                        body_present: !!body, visible_text_present: !!text.trim(),
                        verification_marker: captcha || frame, denial_marker: denied};
                }"""), timeout=2)
                snapshot = {"url": safe_url(page.url), "ready_state": state.get("ready_state")
                            if state.get("ready_state") in ("loading", "interactive", "complete") else "unknown"}
                for field in ("title_present", "body_present", "visible_text_present", "verification_marker", "denial_marker"):
                    snapshot[field] = state.get(field) is True
                if snapshot != previous:
                    self.trace("rejected_page_state", **snapshot)
                    previous = snapshot
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(1.0, remaining))
        except (PlaywrightError, TimeoutError) as exc:
            self.trace("rejected_page_diagnostics_error", error=type(exc).__name__)
        finally:
            self.trace("rejected_page_diagnostics_finished", page_closed=page.is_closed())

    async def browser(self, page_url:''')
    replace('        from playwright.async_api import async_playwright\n', '        from playwright.async_api import Error as PlaywrightError\n        from playwright.async_api import async_playwright\n')
    replace('            browser = await pw.chromium.launch(headless=False)\n', '''            try:
                browser = await pw.chromium.launch(headless=False)
            except PlaywrightError as exc:
                self.trace("browser_launch_failed", error=type(exc).__name__)
                if "Executable doesn't exist" in str(exc):
                    raise LiveError("Chromium отсутствует. Установите браузер Playwright в var/browser.") from exc
                raise LiveError("Не удалось запустить Chromium; см. журнал.") from exc
''')
    replace('                page.on("response", observe)\n', '''                def request_failed(request):
                    if allowed_url(request.url, self.market):
                        self.trace("browser_request_failed", url=safe_url(request.url),
                                   resource_type=request.resource_type)

                page.on("response", observe)
                page.on("requestfailed", request_failed)
                started = time.monotonic()
''')
    replace('                if nav is not None:\n                    self.progress(f"Playwright document HTTP {nav.status}")\n', '''                if nav is not None:
                    self.trace("browser_navigation_finished", url=safe_url(nav.url), status=nav.status,
                               elapsed_ms=round((time.monotonic() - started) * 1000))
                    self.progress(f"Playwright document HTTP {nav.status}")
                    if nav.status == 498:
                        self.deny(498, nav.url, reason="browser_document_rejected")
                        await self.diagnose_rejected_page(page, self.cfg.browser_observe_seconds)
                        raise AccessDenied("HTTP 498: сайт отклонил браузерный запрос; см. журнал диагностики")
''')
    text = text.rstrip() + '\n\n' + MARK + '\n'
    changes[REL] = text

new_test = '''"""Offline regression tests for HTTP 498 and passive page diagnostics."""
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import AccessDenied
from reviewlens.marketplaces.live.transport import DENIED, LiveConfig, Transport


@pytest.mark.asyncio
async def test_http_498_is_not_retried(config_root: Path):
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    calls = []

    def reject(request):
        calls.append(request.url)
        return httpx.Response(498)

    await t.client.aclose()
    t.client = httpx.AsyncClient(transport=httpx.MockTransport(reject))
    try:
        with pytest.raises(AccessDenied, match="498"):
            await t.get(cfg.wb_detail_url)
        assert len(calls) == 1
        assert Marketplace.WB in DENIED
    finally:
        DENIED.pop(Marketplace.WB, None)
        await t.close()


@pytest.mark.asyncio
async def test_rejected_page_diagnostics_is_passive_and_redacted(config_root: Path):
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    page = Mock()
    page.url = "https://www.wildberries.ru/catalog/42/feedbacks?secret=PRIVATE_TEST"
    page.is_closed.return_value = False
    page.bring_to_front = AsyncMock()
    page.evaluate = AsyncMock(return_value={
        "ready_state": "complete", "title_present": True, "body_present": True,
        "visible_text_present": True, "verification_marker": False, "denial_marker": True,
        "body": "PRIVATE_TEST",
    })
    try:
        await t.diagnose_rejected_page(page, 0)
        page.goto.assert_not_called()
        page.reload.assert_not_called()
        page.evaluate.assert_awaited_once()
        log = (config_root / "var/logs/live-collection.log").read_text(encoding="utf-8")
        assert '"event": "rejected_page_state"' in log
        assert '"denial_marker": true' in log
        assert "PRIVATE_TEST" not in log
    finally:
        await t.close()

@pytest.mark.asyncio
async def test_browser_498_closes_after_diagnostics(config_root: Path, monkeypatch):
    from playwright import async_api

    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    url = "https://www.wildberries.ru/catalog/42/feedbacks?imtId=43"
    page = Mock(url=url)
    page.goto = AsyncMock(return_value=Mock(status=498, url=url))
    context = Mock(new_page=AsyncMock(return_value=page))
    browser = Mock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = Mock(chromium=Mock(launch=AsyncMock(return_value=browser)))
    monkeypatch.setattr(async_api, "async_playwright", lambda: manager)
    diagnostic = AsyncMock()
    monkeypatch.setattr(t, "diagnose_rejected_page", diagnostic)
    dom = AsyncMock()
    try:
        with pytest.raises(AccessDenied, match="498"):
            await t.browser(url, lambda _: True, dom=dom)
        diagnostic.assert_awaited_once_with(page, cfg.browser_observe_seconds)
        page.goto.assert_awaited_once()
        page.reload.assert_not_called()
        dom.assert_not_awaited()
        browser.close.assert_awaited_once()
        assert Marketplace.WB in DENIED
    finally:
        DENIED.pop(Marketplace.WB, None)
        await t.close()
'''
test_path = ROOT / TEST
if test_path.exists():
    if ast.dump(ast.parse(test_path.read_text(encoding='utf-8-sig'))) != ast.dump(ast.parse(new_test)):
        raise SystemExit(f'Conflict: {TEST}; existing file differs')
else:
    changes[TEST] = new_test
for name, data in changes.items():
    ast.parse(data, filename=name)
    print(('WILL UPDATE ' if (ROOT/name).exists() else 'WILL CREATE ') + name)
if PREVIEW:
    print(f'PREVIEW: {len(changes)} files, no writes')
    sys.exit(0)
if changes:
    backup = ROOT / 'var/backups' / ('stage10_4-' + uuid4().hex)
    for name in changes:
        p = ROOT / name
        if p.exists():
            dest = backup / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
    print(f'BACKUP {backup}')
    for name, data in changes.items():
        p = ROOT / name
        p.parent.mkdir(parents=True, exist_ok=True)
        temp = p.with_name(p.name + '.stage104.tmp')
        temp.write_text(data, encoding='utf-8', newline='\n')
        os.replace(temp, p)
        print(f'WRITTEN {name}')
print(f'STAGE 10.4 FILES READY ({len(changes)} written)')

'@
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ('reviewlens-stage104-' + [guid]::NewGuid().ToString('N') + '.py')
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
    & $python -m ruff check src/reviewlens/marketplaces/live/transport.py tests/unit/test_live_498.py --select I001 --fix
    if ($LASTEXITCODE -ne 0) { throw 'Import check failed; files preserved.' }
    & $python -m ruff check src tests migrations
    if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed; files preserved.' }
} finally { Pop-Location }
