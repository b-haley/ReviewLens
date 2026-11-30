"""Offline DOM contract tests; no real user data embedded."""
from unittest.mock import AsyncMock, Mock

import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import AccessDenied, ContractError
from reviewlens.marketplaces.live.transport import DENIED, LiveConfig, Transport
from reviewlens.marketplaces.live.wb_visible import parse_visible_html, wb_page_sku


def test_visible_cards_keep_unattributed_and_exclude_seller():
    html = '''<ul data-testid="feedbacks-comments-list"><li data-testid="feedbacks-list-item">
      <meta itemprop="author" content="TEST_PERSON"><meta itemprop="itemReviewed" content="">
      <span class="stars-line star5"></span><span class="stars-line star5"></span>
      <span class="itemDateWrapper--abc">Сегодня, 10:00</span>
      <p itemprop="reviewBody">Buyer text<span data-feedback-text-trailing="true">Ещё</span></p>
      <p class="sellerReplyText--abc">Seller text</p>
      <div class="content--x"><div class="container--x"><span class="title--x">Плюсы товара</span><ul><li>качество</li></ul></div></div>
      </li></ul>'''
    result = parse_visible_html(html, page_sku=42)
    assert result["count"] == 1
    assert result["rating_counts"]["5"] == 1
    assert result["reviews"][0]["text"] == "Buyer text"
    assert result["reviews"][0]["review_sku"] is None
    assert result["reviews"][0]["review_id"] is None
    assert result["reviews"][0]["tags"][0]["values"] == ["качество"]
    assert result["eligible_for_sku_score"] is False
    assert "TEST_PERSON" not in str(result)
    assert "Seller text" not in str(result)


def test_conflicting_rating_is_not_guessed():
    result = parse_visible_html('<li data-testid="feedbacks-list-item"><span class="stars-line star1"></span><span class="stars-line star5"></span></li>')
    assert result["unrated_count"] == 1
    assert result["text_count"] == 0


def test_page_identity():
    assert wb_page_sku("https://www.wildberries.ru/catalog/42/feedbacks?imtId=43") == 42
    assert wb_page_sku("https://evil.example/catalog/42/feedbacks") is None
    assert wb_page_sku("https://www.wildberries.ru/catalog/42/detail.aspx") is None


# Browser mock: only a successful main document may reach the fallback.


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 403])
async def test_visible_fallback_only_after_success(config_root, monkeypatch, status):
    from playwright import async_api

    cfg = LiveConfig.load(config_root).model_copy(update={"browser_observe_seconds": 0})
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    url = "https://www.wildberries.ru/catalog/42/feedbacks?imtId=43"
    page = Mock(url=url)
    page.is_closed.return_value = False
    events = {}
    page.on.side_effect = lambda name, callback: events.update({name: callback})
    doc = Mock(status=status, url=url, frame=page.main_frame, request=Mock(resource_type="document"),
               headers={"content-type": "text/html"})

    async def goto(*args, **kwargs):
        events["response"](doc)
        return doc

    page.goto = AsyncMock(side_effect=goto)
    context = Mock(new_page=AsyncMock(return_value=page))
    browser = Mock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = Mock(chromium=Mock(launch=AsyncMock(return_value=browser)))
    monkeypatch.setattr(async_api, "async_playwright", lambda: manager)
    fallback = AsyncMock(return_value="Visible snapshot saved; SKU unconfirmed")
    try:
        if status == 200:
            with pytest.raises(ContractError, match="Visible snapshot saved"):
                await t.browser(url, lambda _: False, dom_fallback=fallback)
            fallback.assert_awaited_once_with(page)
        else:
            with pytest.raises(AccessDenied):
                await t.browser(url, lambda _: False, dom_fallback=fallback)
            fallback.assert_not_awaited()
        page.goto.assert_awaited_once()
        browser.close.assert_awaited_once()
    finally:
        DENIED.pop(Marketplace.WB, None)
        await t.close()

# ReviewLens 10.6: visible WB review observations
