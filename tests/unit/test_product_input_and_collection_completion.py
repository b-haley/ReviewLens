"""Regression tests for product-only desktop input and task completion."""

from unittest.mock import AsyncMock, Mock

import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live import dom_pool
from reviewlens.marketplaces.live.completion import collection_complete
from reviewlens.marketplaces.live.contracts import AccessDenied
from reviewlens.marketplaces.live.transport import (
    DENIED,
    SERVER_BROWSER,
    SERVER_BROWSER_CONTEXT,
    LiveConfig,
    allowed_url,
)


@pytest.mark.parametrize(("count", "limit", "all_reviews", "exhausted", "reason", "expected"), [
    (400, 400, False, False, "requested_limit", True),
    (399, 400, False, False, "requested_limit", False),
    (250, 400, False, True, "source_coverage_unknown", True),
    (250, 400, False, False, "no_growth", False),
    (400, 400, False, False, "http_498", False),
    (400, 400, False, False, "access_denied_cached", False),
    (400, 400, True, False, "requested_limit", False),
    (250, 400, True, True, "source_coverage_unknown", True),
    (250, 400, True, False, "no_growth", False),
    (200, 400, False, False, "configured_limit", False),
    (0, 400, False, True, "source_coverage_unknown", False),
])
def test_collection_completion(count, limit, all_reviews, exhausted, reason, expected):
    assert collection_complete(count=count, limit=limit, all_reviews=all_reviews,
                               exhausted=exhausted, reason=reason) is expected


def test_product_only_picker(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from reviewlens.ui.visuals import MarketplacePicker

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None
    picker = MarketplacePicker(allow_query=False)
    picker.set_input("мужские джинсы")
    assert picker.selection_error()
    assert all(not button.isEnabled() for button in picker.buttons.values())
    picker.set_input("1344645473")
    assert not picker.selection_error()
    assert picker.currentData() == "wb"
    picker.set_input("https://foreign.example/product/123/")
    assert picker.selection_error()
    picker.set_input("https://www.wildberries.ru/catalog/123/detail.aspx")
    assert not picker.selection_error()
    assert picker.currentData() == "wb"
    picker.close()


@pytest.mark.parametrize("browser_mode", ["desktop", "headless", "visible"])
@pytest.mark.parametrize("mode", ["recovered", "denied", "direct"])
async def test_reviews_use_one_browser_and_wait_for_render(config_root, monkeypatch, mode, browser_mode):
    from playwright import async_api

    sku = 450923645
    urls = []
    product_url = f"https://www.wildberries.ru/catalog/{sku}/detail.aspx"
    reviews_url = f"https://www.wildberries.ru/catalog/{sku}/feedbacks"
    snapshot = {"count": 1, "scope": "test", "stop_reason": "requested_limit"}
    page = Mock()
    page.close = AsyncMock()
    page.is_closed.return_value = False
    page.title = AsyncMock(return_value="Wildberries")
    page.locator.return_value.count = AsyncMock(return_value=0)
    review_visible = page.locator.return_value.first.is_visible = AsyncMock(side_effect=[False, True])
    page.evaluate = AsyncMock(side_effect=["loading", "interactive", "complete"])
    events = {}
    page.on.side_effect = lambda name, callback: events.update({name: callback})

    def document(url, status):
        response = Mock(status=status, url=url, frame=page.main_frame,
                        request=Mock(resource_type="document"), headers={})
        events["response"](response)
        return response

    async def goto(url, **kwargs):
        urls.append(url)
        page.url = url
        if url == product_url:
            if mode == "denied":
                return document(url, 403)
            initial = document(url, 498)
            document(url, 200)
            return initial
        return document(url, 200)

    page.goto = AsyncMock(side_effect=goto)
    context = Mock(new_page=AsyncMock(return_value=page), route=AsyncMock(), close=AsyncMock())
    browser = Mock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    launch = AsyncMock(return_value=browser)
    manager = AsyncMock()
    manager.__aenter__.return_value = Mock(chromium=Mock(launch=launch))
    monkeypatch.setattr(async_api, "async_playwright", lambda: manager)

    async def collect(current, *args, **kwargs):
        assert current is page and current.url == reviews_url
        assert page.evaluate.await_count == 3 and review_visible.await_count == 2
        return snapshot

    monkeypatch.setattr(dom_pool, "collect_rendered", collect)
    monkeypatch.setattr(dom_pool, "save_snapshot", lambda root, snapshot: root / "test.json")
    cfg = LiveConfig.load(config_root)
    server_browser = browser_mode != "desktop"
    if server_browser:
        cfg = cfg.for_server_browser()
    value = f"{reviews_url}?imtId=43" if mode == "direct" else str(sku)
    args = (config_root, cfg, Marketplace.WB, sku, value, 1, lambda _: None)
    token = SERVER_BROWSER.set(browser if server_browser else None)
    context_token = SERVER_BROWSER_CONTEXT.set(context if browser_mode == "visible" else None)
    try:
        if mode == "denied":
            with pytest.raises(AccessDenied, match="403"):
                await dom_pool.collect_pool(*args)
            assert urls == [product_url]
        else:
            assert await dom_pool.collect_pool(*args) == snapshot
            assert urls == ([reviews_url] if mode == "direct" else [product_url, reviews_url])
        context.new_page.assert_awaited_once()
        page.reload.assert_not_called()
        if browser_mode == "visible":
            launch.assert_not_awaited()
            browser.new_context.assert_not_awaited()
            page.close.assert_awaited_once()
            context.close.assert_not_awaited()
            browser.close.assert_not_awaited()
        elif server_browser:
            launch.assert_not_awaited()
            context.close.assert_awaited_once()
            browser.close.assert_not_awaited()
        else:
            launch.assert_awaited_once()
            browser.close.assert_awaited_once()
    finally:
        SERVER_BROWSER_CONTEXT.reset(context_token)
        SERVER_BROWSER.reset(token)
        DENIED.pop(Marketplace.WB, None)
    assert not allowed_url("https://card.wb.ru/cards/v4/detail", Marketplace.WB)
