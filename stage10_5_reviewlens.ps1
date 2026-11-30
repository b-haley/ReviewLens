# ReviewLens stage 10.5: observe final main document.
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
MARK = '# ReviewLens 10.5: observe final main document'
changes = {}

def replace(text, old, new):
    if text.count(old) != 1:
        raise SystemExit(f'Conflict: expected one match, got {text.count(old)}\n{old[:400]}')
    return text.replace(old, new, 1)

text = (ROOT / REL).read_text(encoding='utf-8-sig')
if MARK not in text:
    if '# ReviewLens 10.4: rejected-page diagnostics' not in text:
        raise SystemExit('Stage 10.4 is required')
    text = replace(text, '    async def browser(self, page_url:', '''    async def observe_document_recovery(self, page, seconds: float, latest_document: Callable):
        """Observe site-initiated navigation only; no reload or challenge manipulation."""
        deadline = time.monotonic() + min(seconds, 20.0)
        self.trace("browser_document_pending", status=498)
        self.progress("HTTP 498: ожидание итогового ответа страницы (до 20 секунд).")
        while not page.is_closed():
            if not allowed_url(page.url, self.market):
                break
            response = latest_document()
            if response is not None:
                self.trace("browser_document_recovered", status=200, url=safe_url(response.url))
                self.progress("Playwright: итоговый документ HTTP 200")
                return response
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.25, remaining))
        self.trace("browser_document_recovery_failed", status=498)
        return None

    async def browser(self, page_url:''')
    text = replace(text, '                restricted = []\n', '                restricted = []\n                main_documents = []\n')
    text = replace(text, '                    if document:\n                        counts["document_responses"] += 1\n', '''                    if document:
                        counts["document_responses"] += 1
                        if response.frame == page.main_frame:
                            main_documents.append(response)
                            if response.status == 200:
                                responses.clear()
''')
    text = replace(text, '''                    if nav.status == 498:
                        self.deny(498, nav.url, reason="browser_document_rejected")
                        await self.diagnose_rejected_page(page, self.cfg.browser_observe_seconds)
                        raise AccessDenied("HTTP 498: сайт отклонил браузерный запрос; см. журнал диагностики")
''', '''                    if nav.status == 498:
                        initial = nav
                        if self.market == Marketplace.WB and same_document(nav.url, page_url):
                            def latest_document():
                                # Only the initial main document is provisional. Other refusals remain fatal.
                                for response in restricted:
                                    if response is not initial and response.request != initial.request:
                                        if response.status == 429:
                                            COOLDOWN[self.market] = time.monotonic() + retry_after(response.headers.get("retry-after"))
                                        else:
                                            self.deny(response.status, response.url)
                                        classify(response.status)
                                if not main_documents:
                                    return None
                                last = main_documents[-1]
                                if (last.status == 200 and same_document(last.url, page_url)
                                        and same_document(page.url, page_url)):
                                    return last
                                return None

                            nav = await self.observe_document_recovery(page, self.cfg.browser_observe_seconds, latest_document)
                        else:
                            await self.diagnose_rejected_page(page, self.cfg.browser_observe_seconds)
                            nav = None
                        if nav is None:
                            self.deny(498, initial.url, reason="browser_document_rejected")
                            raise AccessDenied("HTTP 498: итоговый доступ к странице не подтверждён; см. журнал")
                        restricted[:] = [r for r in restricted if r is not initial and r.request != initial.request]
''')
    text = replace(text, '                raise ContractError("Браузер не получил проверяемые данные; контракт страницы требует проверки")', """                self.trace("browser_contract_timeout", matched_responses=counts["matched_responses"],
                           document_responses=counts["document_responses"], dom_available=dom is not None)
                raise ContractError("Браузер не получил проверяемые данные; контракт страницы требует проверки")""")
    # Add URL comparison helper before existing same_api; exact origin/path and query (order independent).
    text = replace(text, 'def same_api(url:', '''def same_document(url: str, target: str) -> bool:
    a, b = urlsplit(url), urlsplit(target)
    return (a.scheme, a.netloc, a.path, parse_qs(a.query, keep_blank_values=True)) == (
        b.scheme, b.netloc, b.path, parse_qs(b.query, keep_blank_values=True))


def same_api(url:''')
    changes[REL] = text.rstrip() + '\n\n' + MARK + '\n'

# Update the old integration-style test to reflect the new passive wait method.
test = (ROOT / TEST).read_text(encoding='utf-8-sig')
if '# ReviewLens 10.5 regression scenarios' not in test:
    test = replace(test, '    diagnostic = AsyncMock()\n    monkeypatch.setattr(t, "diagnose_rejected_page", diagnostic)', '    diagnostic = AsyncMock(return_value=None)\n    monkeypatch.setattr(t, "observe_document_recovery", diagnostic)')
    test = replace(test, '        diagnostic.assert_awaited_once_with(page, cfg.browser_observe_seconds)', '        diagnostic.assert_awaited_once()\n        assert diagnostic.call_args.args[:2] == (page, cfg.browser_observe_seconds)')
    test = replace(test, 'from reviewlens.marketplaces.live.contracts import AccessDenied', 'from reviewlens.marketplaces.live.contracts import AccessDenied, RateLimited')
    test = replace(test, 'from reviewlens.marketplaces.live.transport import DENIED,', 'from reviewlens.marketplaces.live.transport import COOLDOWN, DENIED,')
    test += '''

@pytest.mark.asyncio
@pytest.mark.parametrize("final_status, final_path, succeeds", [
    (200, "/catalog/42/feedbacks?imtId=43", True),
    (200, "/catalog/99/feedbacks?imtId=43", False),
    (403, "/catalog/42/feedbacks?imtId=43", False),
    (429, "/catalog/42/feedbacks?imtId=43", False),
])
async def test_site_initiated_document_navigation(config_root: Path, monkeypatch, final_status, final_path, succeeds):
    from playwright import async_api

    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    url = "https://www.wildberries.ru/catalog/42/feedbacks?imtId=43"
    page = Mock(url=url)
    page.is_closed.return_value = False
    page.title = AsyncMock(return_value="Reviews")
    page.locator.return_value.count = AsyncMock(return_value=0)
    events = {}
    page.on.side_effect = lambda name, callback: events.update({name: callback})

    def document(status, path):
        return Mock(status=status, url=path, frame=page.main_frame,
                    request=Mock(resource_type="document"), headers={"content-type": "text/html"})

    first = document(498, url)
    final = document(final_status, "https://www.wildberries.ru" + final_path)

    async def goto(*args, **kwargs):
        events["response"](first)
        events["response"](final)
        page.url = final.url
        return first

    page.goto = AsyncMock(side_effect=goto)
    context = Mock(new_page=AsyncMock(return_value=page))
    browser = Mock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = Mock(chromium=Mock(launch=AsyncMock(return_value=browser)))
    monkeypatch.setattr(async_api, "async_playwright", lambda: manager)
    # Avoid a real 20-second timeout on an invalid final document.
    original = t.observe_document_recovery

    async def immediate(page, seconds, latest_document):
        return await original(page, 0, latest_document)

    monkeypatch.setattr(t, "observe_document_recovery", immediate)
    dom = AsyncMock(return_value={"feedbacks": []})
    try:
        if succeeds:
            assert await t.browser(url, lambda _: False, dom=dom) == {"feedbacks": []}
            assert Marketplace.WB not in DENIED
            dom.assert_awaited_once()
        else:
            with pytest.raises(RateLimited if final_status == 429 else AccessDenied):
                await t.browser(url, lambda _: False, dom=dom)
            dom.assert_not_awaited()
            if final_status == 429:
                assert Marketplace.WB in COOLDOWN
            else:
                assert Marketplace.WB in DENIED
        page.goto.assert_awaited_once()
        page.reload.assert_not_called()
        browser.close.assert_awaited_once()
    finally:
        DENIED.pop(Marketplace.WB, None)
        COOLDOWN.pop(Marketplace.WB, None)
        await t.close()

# ReviewLens 10.5 regression scenarios
'''
    changes[TEST] = test

for name, data in changes.items():
    ast.parse(data, filename=name)
    print('WILL UPDATE ' + name)
if PREVIEW:
    print(f'PREVIEW: {len(changes)} files, no writes')
    sys.exit(0)
if changes:
    backup = ROOT / 'var/backups' / ('stage10_5-' + uuid4().hex)
    for name in changes:
        dest = backup / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    print(f'BACKUP {backup}')
    for name, data in changes.items():
        p = ROOT / name
        temp = p.with_name(p.name + '.stage105.tmp')
        temp.write_text(data, encoding='utf-8', newline='\n')
        os.replace(temp, p)
        print(f'WRITTEN {name}')
print(f'STAGE 10.5 FILES READY ({len(changes)} written)')

'@
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ('reviewlens-stage105-' + [guid]::NewGuid().ToString('N') + '.py')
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
