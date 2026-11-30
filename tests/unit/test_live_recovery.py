"""Offline regression tests for direct review routes and cached recovery."""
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
