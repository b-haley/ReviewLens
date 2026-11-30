from pathlib import Path

import pytest
from pydantic import ValidationError

from reviewlens.collectors.ozon import collect_ozon, collect_reviews
from reviewlens.marketplaces.ozon.adapter import FixtureOzonSource, ReviewPage
from reviewlens.marketplaces.ozon.identity import OzonSourceError, parse_product_url
from reviewlens.marketplaces.ozon.schemas import OzonDataset
from reviewlens.normalization.ozon_reviews import normalize_review


@pytest.fixture
def source() -> FixtureOzonSource:
    return FixtureOzonSource.from_file(
        Path(__file__).resolve().parents[1] / "fixtures/ozon/synthetic.json",
    )


@pytest.mark.asyncio
async def test_shared_pool_and_unknown_variant(source: FixtureOzonSource) -> None:
    batches = await collect_ozon(source, query=None, sku=930002,
                               card_limit=10, review_limit=10, max_pages=5)
    assert len(batches) == 1
    batch = batches[0]
    assert len(batch.variants) == 3
    assert {v.model_name for v in batch.variants} == {"A", "B"}
    assert len(batch.reviews) == 4 and batch.exhausted
    assert source.page_calls == 2
    items = [normalize_review(r, batch.card, batch.variants, "test") for r in batch.reviews]
    assert items[0][1].text_normalized == "Great audio!"
    assert items[0][1].text_lexical == "great audio"
    assert items[0][1].text_hash is not None
    assert items[0][1].has_photo is False
    assert items[1][1].has_photo is None
    assert items[-1][0].variant_id is None
    assert items[-1][1].text_hash is None
    assert items[0][0].variant_id != items[2][0].variant_id


@pytest.mark.asyncio
async def test_limit_empty_pool_and_page_cap(source: FixtureOzonSource) -> None:
    items, exhausted = await collect_reviews(source, 830001, 2, 5)
    assert len(items) == 2 and not exhausted and source.page_calls == 1
    assert await collect_reviews(source, 830002, 10, 5) == ((), True)
    with pytest.raises(OzonSourceError, match="Page limit"):
        await collect_reviews(source, 830001, 10, 1)


@pytest.mark.asyncio
async def test_repeated_cursor(source: FixtureOzonSource) -> None:
    class LoopingSource(FixtureOzonSource):
        async def review_page(self, linked_pool_id: int, cursor: str | None) -> ReviewPage:
            return ReviewPage((), "same")

    with pytest.raises(OzonSourceError, match="Repeated"):
        await collect_reviews(LoopingSource(source.dataset), 830001, 2, 5)


def test_cross_pool_attribution_rejected(source: FixtureOzonSource) -> None:
    data = source.dataset.model_dump(mode="json")
    data["pools"][0]["pages"][0][0]["sku"] = 930004
    with pytest.raises(ValidationError):
        OzonDataset.model_validate(data)


def test_product_url() -> None:
    assert parse_product_url("https://www.ozon.ru/product/demo-speaker-930001/?x=1") == 930001
    assert parse_product_url("https://ozon.ru/product/930001/") == 930001
    for value in ("https://ozon.ru.evil.test/product/1/",
                  "http://ozon.ru/product/1/", "https://ozon.ru/product/0/",
                  "https://ozon.ru@evil.test/product/1/", "https://ozon.ru/product/1/#x"):
        with pytest.raises(OzonSourceError):
            parse_product_url(value)

@pytest.mark.asyncio
async def test_query_card_limit(source: FixtureOzonSource) -> None:
    batches = await collect_ozon(source, query="speakers", sku=None,
                               card_limit=1, review_limit=10, max_pages=5)
    assert len(batches) == 1 and len(batches[0].variants) == 3
    assert source.page_calls == 2


@pytest.mark.asyncio
async def test_conflicting_duplicate_is_not_silently_ignored(source: FixtureOzonSource) -> None:
    class ConflictingSource(FixtureOzonSource):
        async def review_page(self, linked_pool_id: int, cursor: str | None) -> ReviewPage:
            page = await super().review_page(linked_pool_id, cursor)
            if cursor is not None:
                changed = page.items[0].model_copy(update={"rating": 1})
                return ReviewPage((changed, *page.items[1:]), page.next_cursor)
            return page

    with pytest.raises(OzonSourceError, match="Conflicting duplicate"):
        await collect_reviews(ConflictingSource(source.dataset), 830001, 10, 5)


@pytest.mark.asyncio
async def test_scoring_reuses_model_partition(source: FixtureOzonSource, config_root: Path) -> None:
    from reviewlens.config.loader import load_settings
    from reviewlens.scoring.statistical import analyze_card

    settings = load_settings(config_root)
    batch, = await collect_ozon(source, query=None, sku=930002,
                                card_limit=1, review_limit=10, max_pages=5)
    revisions = tuple(normalize_review(raw, batch.card, batch.variants,
                                       settings.app.normalization_version)[1] for raw in batch.reviews)
    score = analyze_card(batch.card, batch.variants, revisions, settings,
                         exhausted=batch.exhausted, min_reviews=settings.collection.limits.default_min_reviews)
    assert [group.sample_size for group in score.groups] == [2, 1]
    assert score.unknown_reviews == 1
    assert score.score is None
    assert score.external_card_id == "synthetic:ozon:pool:830001"
