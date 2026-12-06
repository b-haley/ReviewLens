from pathlib import Path

import pytest
from pydantic import ValidationError

from reviewlens.collectors.wb import collect_reviews, collect_wb
from reviewlens.marketplaces.wb.adapter import FixtureWbSource, ReviewPage
from reviewlens.marketplaces.wb.identity import WbSourceError, parse_product_url
from reviewlens.marketplaces.wb.schemas import WbDataset
from reviewlens.normalization.wb_reviews import normalize_review


@pytest.fixture
def source() -> FixtureWbSource:
    return FixtureWbSource.from_file(
        Path(__file__).resolve().parents[1] / "fixtures/wb/synthetic.json",
    )


@pytest.mark.asyncio
async def test_shared_pool_and_unknown_variant(source: FixtureWbSource) -> None:
    batches = await collect_wb(source, query=None, nm_id=910002,
                               card_limit=10, review_limit=10, max_pages=5)
    assert len(batches) == 1
    batch = batches[0]
    assert len(batch.variants) == 3
    assert {v.model_name for v in batch.variants} == {"A", "B"}
    assert len(batch.reviews) == 4 and batch.exhausted
    assert source.page_calls == 2
    items = [normalize_review(r, batch.card, batch.variants, "test") for r in batch.reviews]
    assert items[0][1].text_normalized == "Great sound!"
    assert items[0][1].text_lexical == "great sound"
    assert items[0][1].text_hash is not None
    assert items[0][1].has_photo is False
    assert items[1][1].has_photo is None
    assert items[-1][0].variant_id is None
    assert items[-1][1].text_hash is None
    assert items[0][0].variant_id != items[2][0].variant_id


@pytest.mark.asyncio
async def test_limit_empty_pool_and_page_cap(source: FixtureWbSource) -> None:
    items, exhausted = await collect_reviews(source, 810001, 2, 5)
    assert len(items) == 2 and not exhausted and source.page_calls == 1
    assert await collect_reviews(source, 810002, 10, 5) == ((), True)
    with pytest.raises(WbSourceError, match="Page limit"):
        await collect_reviews(source, 810001, 10, 1)


@pytest.mark.asyncio
async def test_repeated_cursor(source: FixtureWbSource) -> None:
    class LoopingSource(FixtureWbSource):
        async def review_page(self, imt_id: int, cursor: str | None) -> ReviewPage:
            return ReviewPage((), "same")

    with pytest.raises(WbSourceError, match="Repeated"):
        await collect_reviews(LoopingSource(source.dataset), 810001, 2, 5)


def test_cross_pool_attribution_rejected(source: FixtureWbSource) -> None:
    data = source.dataset.model_dump(mode="json")
    data["pools"][0]["pages"][0][0]["nm_id"] = 910004
    with pytest.raises(ValidationError):
        WbDataset.model_validate(data)


def test_product_url() -> None:
    assert parse_product_url("https://www.wildberries.ru/catalog/910001/detail.aspx?x=1") == 910001
    for value in ("https://wildberries.ru.evil.test/catalog/1/detail.aspx",
                  "http://wildberries.ru/catalog/1/detail.aspx",
                  "https://wildberries.ru/catalog/0/detail.aspx"):
        with pytest.raises(WbSourceError):
            parse_product_url(value)


@pytest.mark.asyncio
async def test_query_card_limit(source: FixtureWbSource) -> None:
    batches = await collect_wb(source, query="headphones", nm_id=None,
                               card_limit=1, review_limit=10, max_pages=5)
    assert len(batches) == 1 and len(batches[0].variants) == 3
    assert source.page_calls == 2


@pytest.mark.asyncio
async def test_conflicting_duplicate_is_not_silently_ignored(source: FixtureWbSource) -> None:
    class ConflictingSource(FixtureWbSource):
        async def review_page(self, imt_id: int, cursor: str | None) -> ReviewPage:
            page = await super().review_page(imt_id, cursor)
            if cursor is not None:
                changed = page.items[0].model_copy(update={"rating": 1})
                return ReviewPage((changed, *page.items[1:]), page.next_cursor)
            return page

    with pytest.raises(WbSourceError, match="Conflicting duplicate"):
        await collect_reviews(ConflictingSource(source.dataset), 810001, 10, 5)
