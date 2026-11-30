"""Offline contract samples, not recorded or verified marketplace responses."""
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace, RunStatus
from reviewlens.marketplaces.live.contracts import (
    AccessDenied,
    ContractError,
    LiveError,
    ozon_reviews,
    parse_input,
    safe_next,
    wb_products,
    wb_reviews,
)
from reviewlens.marketplaces.live.source import Storefront
from reviewlens.marketplaces.live.transport import (
    COOLDOWN,
    DENIED,
    LiveConfig,
    Transport,
)
from reviewlens.orchestration.scheduler import TaskQueue
from reviewlens.ui.service import AnalysisRequest, analyze_request


def test_resolve_and_reject_foreign_urls():
    assert parse_input(Marketplace.OZON, "https://www.wildberries.ru/catalog/42/detail.aspx")[:2] == (Marketplace.WB, 42)
    assert parse_input(Marketplace.OZON, "42")[:2] == (Marketplace.OZON, 42)
    with pytest.raises(LiveError):
        parse_input(Marketplace.WB, "https://www.wildberries.ru.evil.invalid/catalog/42/detail.aspx")
    with pytest.raises(ContractError):
        safe_next("https://evil.invalid/product/42/reviews/", 42)


def test_contracts_and_ozon_paging():
    wb = wb_products({"data": {"products": [{"id": 42, "root": 10, "name": "Товар"}]}})[0]
    assert wb.pool == 10
    review = {"id": "r1", "nmId": 42, "createdDate": "2026-01-01T10:00:00Z", "productValuation": 5}
    assert wb_reviews({"feedbacks": [review]}).reviews[0].sku == 42
    with pytest.raises(ContractError):
        wb_reviews({"unexpected": []})
    page = ozon_reviews({"widgetStates": {"webListReviews-1": json.dumps({
        "reviews": [{"uuid": "r2", "itemId": "42", "publishedAt": 1767225600,
                     "content": {"score": 4, "comment": "Реальный формат теста"}}],
        "paging": {"page": 1, "nextButton": {"text": "Далее"}},
    })}}, "/product/42/reviews/?reviewsVariantMode=1")
    assert page.reviews[0].sku == 42 and page.reviews[0].id == "r2"
    assert safe_next(page.next_path, 42).endswith("page=2")
    assert not page.exhausted


@pytest.mark.asyncio
async def test_forbidden_never_falls_back(config_root: Path):
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None)
    await t.client.aclose()
    t.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403)))
    async def forbidden_browser(*args):
        pytest.fail("403 must not activate browser fallback")
    t.browser = forbidden_browser
    try:
        with pytest.raises(AccessDenied):
            await Storefront(t).detail(42, "/catalog/42/detail.aspx")
    finally:
        DENIED.clear()
        COOLDOWN.clear()
        await t.close()


@pytest.mark.asyncio
async def test_live_pipeline_cache_and_partial(monkeypatch, config_root: Path, tmp_path: Path):
    calls = []
    async def mock_get(self, url, params=None):
        calls.append(url)
        if "detail" in url:
            return {"products": [{"id": 42, "root": 10, "name": "Товар", "brand": "Brand", "feedbacks": 100}]}
        return {"feedbacks": [{"id": str(i), "nmId": sku, "createdDate": datetime.now(UTC).isoformat(),
                               "productValuation": 5, "text": "Тест"}
                              for i, sku in enumerate([42, 42, 43, None])]}
    saved = []
    async def fake_save(root, batch, version):
        saved.append(batch)
    monkeypatch.setattr(Transport, "get", mock_get)
    monkeypatch.setattr("reviewlens.marketplaces.live.service.save_batch", fake_save)
    settings = load_settings(config_root)
    request = AnalysisRequest(Marketplace.WB, "42", False, 1, 200, live=True)
    result = await analyze_request(config_root, request, settings=settings)
    assert result.source == "live" and result.partial
    card = result.cards[0]
    assert card.reviews == 2 and card.other_sku == 1 and card.unattributed == 1
    assert card.result.external_card_id == "live:sku:42"
    assert len(saved) == 1 and len(calls) == 2
    second = await analyze_request(config_root, request, settings=settings)
    assert second == result and len(calls) == 2 and len(saved) == 1
    queue = TaskQueue(1)
    task = queue.submit(request, settings)
    queue.start_next()
    assert queue.finish(task.run.id, result=result).run.status == RunStatus.PARTIAL


def test_no_local_permission_flags(config_root: Path):
    cfg = LiveConfig.load(config_root)
    assert "wb_authorized" not in cfg.model_dump()
    assert "ozon_authorized" not in cfg.model_dump()


@pytest.mark.asyncio
async def test_contract_failure_uses_normal_browser(config_root: Path):
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None)
    await t.client.aclose()
    t.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(404)))
    called = []
    async def normal_browser(page, match):
        called.append(page)
        assert match(cfg.wb_detail_url + "?nm=42&curr=rub&appType=1&dest=-1257786&spp=30&lang=ru")
        return {"products": [{"id": 42, "root": 10, "name": "Товар"}]}
    t.browser = normal_browser
    try:
        source = Storefront(t)
        product = await source.detail(42, "/catalog/42/detail.aspx")
        assert product.sku == 42 and source.transports == {"playwright"} and len(called) == 1
    finally:
        await t.close()


@pytest.mark.asyncio
async def test_rate_limit_applies_to_browser(config_root: Path):
    from reviewlens.marketplaces.live.contracts import RateLimited
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None)
    await t.client.aclose()
    t.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(429, headers={"Retry-After": "120"})))
    try:
        with pytest.raises(RateLimited):
            await Storefront(t).detail(42, "/catalog/42/detail.aspx")
        with pytest.raises(RateLimited):
            await t.browser("https://www.wildberries.ru/catalog/42/detail.aspx", lambda _: True)
    finally:
        COOLDOWN.clear()
        await t.close()

# ReviewLens stage 10.2 diagnostics applied
