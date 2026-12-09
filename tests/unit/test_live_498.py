"""Offline regression tests for HTTP 498 and passive page diagnostics."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live import transport as live_transport
from reviewlens.marketplaces.live.contracts import AccessDenied, RateLimited
from reviewlens.marketplaces.live.transport import (
    COOLDOWN,
    DENIED,
    SERVER_BROWSER,
    LiveConfig,
    Transport,
    http_498_timer,
    reset_http_498_timer,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(("retry_header", "pause"), [(None, 60), ("90", 90)])
async def test_http_498_stops_current_task_and_next_waits(config_root: Path, monkeypatch, retry_header, pause):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(live_transport, "time", SimpleNamespace(monotonic=lambda: clock.now))
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    calls = []

    def reject(request):
        calls.append(clock.now)
        return httpx.Response(498, headers={"Retry-After": retry_header} if retry_header else {})

    def succeed(request):
        calls.append(clock.now)
        return httpx.Response(200, json={"result": "ok"})

    async def wait(seconds, *, message, restriction):
        assert seconds == pause
        assert "HTTP 498" in message
        assert calls == [1000.0]
        assert restriction is DENIED[Marketplace.WB]
        clock.now += seconds

    await t.client.aclose()
    t.client = httpx.AsyncClient(transport=httpx.MockTransport(reject))
    next_task = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    await next_task.client.aclose()
    next_task.client = httpx.AsyncClient(transport=httpx.MockTransport(succeed))
    monkeypatch.setattr(next_task, "wait", wait)
    try:
        with pytest.raises(AccessDenied, match="498"):
            await t.get(cfg.wb_search_url)
        assert calls == [1000.0]
        assert DENIED[Marketplace.WB].retry_at == 1000.0 + pause
        assert await next_task.get(cfg.wb_search_url) == {"result": "ok"}
        with pytest.raises(AccessDenied, match="498"):
            await t.get(cfg.wb_search_url)
        assert calls == [1000.0, 1000.0 + pause]
    finally:
        DENIED.pop(Marketplace.WB, None)
        await t.close()
        await next_task.close()


@pytest.mark.parametrize("retry_header", [None, "120"])
async def test_manual_reset_clears_only_the_local_498_timer(config_root, retry_header):
    market = Marketplace.WB
    transport = Transport(LiveConfig.load(config_root), market, lambda _: None)
    try:
        transport.deny(498, "https://www.wildberries.ru", retry_header=retry_header)
        resettable = retry_header is None
        assert http_498_timer(market)[1] is resettable
        assert reset_http_498_timer(market) is resettable
        assert (http_498_timer(market) is None) is resettable
        with pytest.raises(AccessDenied):
            await transport.gate()
    finally:
        DENIED.pop(market, None)
        await transport.close()


async def test_manual_reset_interrupts_wait_for_the_next_task(config_root):
    market = Marketplace.WB
    cfg = LiveConfig.load(config_root)
    rejected = Transport(cfg, market, lambda _: None)
    waiting = Transport(cfg, market, lambda _: reset_http_498_timer(market))
    try:
        rejected.deny(498, "https://www.wildberries.ru")
        # A reset requested from the UI during the delay makes gate recheck its state.
        await waiting.gate()
        assert http_498_timer(market) is None
    finally:
        DENIED.pop(market, None)
        await rejected.close()
        await waiting.close()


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
    page.goto = AsyncMock(return_value=Mock(status=498, url=url, headers={}))
    context = Mock(new_page=AsyncMock(return_value=page), route=AsyncMock())
    browser = Mock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = Mock(chromium=Mock(launch=AsyncMock(return_value=browser)))
    monkeypatch.setattr(async_api, "async_playwright", lambda: manager)
    diagnostic = AsyncMock(return_value=None)
    monkeypatch.setattr(t, "observe_document_recovery", diagnostic)
    dom = AsyncMock()
    try:
        with pytest.raises(AccessDenied, match="498"):
            await t.browser(url, lambda _: True, dom=dom)
        diagnostic.assert_awaited_once()
        assert diagnostic.call_args.args[:2] == (page, cfg.browser_observe_seconds)
        page.goto.assert_awaited_once()
        page.reload.assert_not_called()
        dom.assert_not_awaited()
        browser.close.assert_awaited_once()
        assert Marketplace.WB in DENIED
    finally:
        DENIED.pop(Marketplace.WB, None)
        await t.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("server_browser", [False, True])
@pytest.mark.parametrize("final_status, final_path, succeeds", [
    (200, "/catalog/42/feedbacks?imtId=43", True),
    (200, "/catalog/99/feedbacks?imtId=43", False),
    (403, "/catalog/42/feedbacks?imtId=43", False),
    (429, "/catalog/42/feedbacks?imtId=43", False),
])
async def test_site_initiated_document_navigation(
    config_root: Path, monkeypatch, server_browser, final_status, final_path, succeeds,
):
    from playwright import async_api

    cfg = LiveConfig.load(config_root)
    if server_browser:
        cfg = cfg.for_server_browser()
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
    context = Mock(new_page=AsyncMock(return_value=page), route=AsyncMock(), close=AsyncMock())
    browser = Mock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = Mock(chromium=Mock(launch=AsyncMock(return_value=browser)))
    monkeypatch.setattr(async_api, "async_playwright", lambda: manager)
    token = SERVER_BROWSER.set(browser if server_browser else None)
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
        if server_browser:
            context.close.assert_awaited_once()
            browser.close.assert_not_awaited()
        else:
            browser.close.assert_awaited_once()
    finally:
        SERVER_BROWSER.reset(token)
        DENIED.pop(Marketplace.WB, None)
        COOLDOWN.pop(Marketplace.WB, None)
        await t.close()
