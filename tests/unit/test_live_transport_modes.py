"""Offline regression tests; not a claim about live storefront responses."""
from pathlib import Path

import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.browser_dom import schema_reviews
from reviewlens.marketplaces.live.contracts import parse_input
from reviewlens.marketplaces.live.source import Storefront
from reviewlens.marketplaces.live.transport import LiveConfig, Transport


def test_feedback_url_preserves_pool():
    assert parse_input(Marketplace.OZON, "https://www.wildberries.ru/catalog/42/feedbacks?imtId=10") == (
        Marketplace.WB, 42, "/catalog/42/feedbacks?imtId=10",
    )


@pytest.mark.asyncio
async def test_browser_mode_independent(config_root: Path):
    cfg = LiveConfig.load(config_root).model_copy(update={"source_mode": "browser"})
    transport = Transport(cfg, Marketplace.WB, lambda _: None)
    urls = []

    async def no_http(*args):
        pytest.fail("browser mode must not initiate an HTTPX request")

    async def browser(url, match, **kwargs):
        urls.append(url)
        if "detail.aspx" in url:
            return {"products": [{"id": 42, "name": "Товар", "root": 10}]}
        return {"feedbacks": [{"id": "r", "nmId": 42, "productValuation": 5,
                               "createdDate": "2026-01-01T10:00:00Z"}]}

    transport.get = no_http
    transport.browser = browser
    try:
        source = Storefront(transport)
        product = await source.detail(42, "/catalog/42/feedbacks?imtId=10")
        page = await source.page(product, None)
        assert len(page.reviews) == 1
        assert product.pool is None  # The URL is not proof of pool membership.
        assert urls == ["https://www.wildberries.ru/catalog/42/feedbacks?imtId=10"]
    finally:
        await transport.close()


def test_schema_reviews_does_not_invent_sku_or_id():
    assert schema_reviews(['{"@type":"Review","reviewBody":"text"}'], 42) is None

# ReviewLens stage 10.1 patch applied

# ReviewLens stage 10.2 diagnostics applied
