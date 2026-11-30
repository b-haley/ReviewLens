# ReviewLens stage 5A: synthetic Ozon adapter and statistical analysis.
# PowerShell 5.1 / 7. No network, database migrations, Docker start or Git operations.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$SkipChecks
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$python = Join-Path $Root '.venv/Scripts/python.exe'
foreach ($required in @('src/reviewlens/config/loader.py', 'src/reviewlens/scoring/statistical.py', 'src/reviewlens/grouping/model_groups.py', 'src/reviewlens/storage/unit_of_work.py', 'config/marketplaces/ozon.yaml', 'config/analysis.yaml', 'config/scoring.yaml', '.gitignore')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $required) -PathType Leaf)) {
        throw "Required stage 1-4 file missing: $required"
    }
}
if (-not $SkipChecks -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Local .venv missing.'
}
$files = [ordered]@{}
$files['src/reviewlens/cli/ozon.py'] = @'
import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from reviewlens.collectors.ozon import collect_ozon
from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CardSort, ReviewSort
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.marketplaces.ozon.adapter import FixtureOzonSource
from reviewlens.marketplaces.ozon.identity import OzonSourceError, parse_product_url
from reviewlens.normalization.ozon_reviews import normalize_review
from reviewlens.scoring.statistical import analyze_card


async def run(args: argparse.Namespace) -> None:
    root = args.root.resolve()
    settings = load_settings(root)
    if not settings.ozon.enabled or settings.ozon.source.mode != "synthetic":
        raise OzonSourceError("OZON demo requires enabled synthetic mode; live is not implemented")
    limits = settings.collection.limits
    card_limit = limits.default_cards if args.cards is None else args.cards
    review_limit = limits.default_reviews if args.reviews is None else args.reviews
    if not 1 <= card_limit <= limits.max_cards or not 1 <= review_limit <= limits.max_reviews:
        raise OzonSourceError("Requested limits exceed collection configuration")
    sorting = settings.collection.sorting
    if (sorting.default_review_sort != ReviewSort.NEWEST
            or sorting.default_card_sort != CardSort.RELEVANCE):
        raise OzonSourceError("Synthetic demo supports relevance/newest only")
    fixture = root / "tests/fixtures/ozon/synthetic.json"
    source = FixtureOzonSource.from_file(fixture)
    batches = await collect_ozon(
        source, query=None if args.url is not None else (
            args.query if args.query is not None else "Demo speakers"
        ),
        sku=parse_product_url(args.url) if args.url is not None else None,
        card_limit=card_limit, review_limit=review_limit,
        max_pages=settings.collection.pagination.max_pages_per_scope,
    )
    print("SOURCE: SYNTHETIC (no Ozon network access)")
    scores = []
    for batch in batches:
        items = tuple(normalize_review(
            raw, batch.card, batch.variants, settings.app.normalization_version,
        ) for raw in batch.reviews)
        unknown = sum(review.variant_id is None for review, _ in items)
        print(f"CARD {batch.card.identity.external_card_id}: "
              f"variants={len(batch.variants)} reviews={len(items)} "
              f"unknown_variant={unknown} exhausted={batch.exhausted}")
        if args.analyze:
            scores.append(asdict(analyze_card(
                batch.card, batch.variants, tuple(revision for _, revision in items), settings,
                exhausted=batch.exhausted, min_reviews=limits.default_min_reviews,
            )))
    print(f"CARDS: {len(batches)}; PAGES: {source.page_calls}")
    if args.analyze:
        print(json.dumps({"source": "synthetic", "marketplace": "ozon", "method": "statistical-v1",
                          "algorithm_version": settings.app.algorithm_version,
                          "analysis_config_hash": build_analysis_config_hash(settings),
                          "score_is_probability": False, "cards": scores}, indent=2, allow_nan=False))
    if args.db_test:
        if not batches:
            raise OzonSourceError("DB smoke requires at least one fixture Card")
        from reviewlens.storage.ozon_demo import smoke_ozon_storage

        await smoke_ozon_storage(root, batches)
        print("OZON STORAGE SMOKE OK (test database; rollback)")
    print("OZON DEMO OK")


def main() -> int:
    parser = argparse.ArgumentParser(description="ReviewLens OZON synthetic adapter demo")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    selector = parser.add_mutually_exclusive_group()
    selector.add_argument("--query")
    selector.add_argument("--url")
    parser.add_argument("--cards", type=int)
    parser.add_argument("--reviews", type=int)
    parser.add_argument("--db-test", action="store_true")
    parser.add_argument("--analyze", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(run(args), loop_factory=asyncio.SelectorEventLoop)
    except (ConfigurationError, OzonSourceError) as exc:
        print(f"OZON DEMO ERROR: {exc}")
        return 1
    except (OSError, SQLAlchemyError, RuntimeError, ValueError):
        print("OZON DEMO ERROR: check synthetic source, config, limits and test DB setup")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'@
$files['src/reviewlens/collectors/ozon.py'] = @'
from dataclasses import dataclass

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity
from reviewlens.marketplaces.ozon.adapter import OzonSource
from reviewlens.marketplaces.ozon.identity import OzonSourceError, fixture_id
from reviewlens.marketplaces.ozon.schemas import OzonProduct, OzonReview


@dataclass(frozen=True, slots=True)
class OzonCollection:
    card: Card
    variants: tuple[Variant, ...]
    reviews: tuple[OzonReview, ...]
    exhausted: bool


async def collect_ozon(
    source: OzonSource, *, query: str | None, sku: int | None,
    card_limit: int, review_limit: int, max_pages: int,
) -> tuple[OzonCollection, ...]:
    if min(card_limit, review_limit, max_pages) < 1:
        raise ValueError("Collection limits must be positive")
    groups: dict[int, list[OzonProduct]] = {}
    for product in await source.discover(query, sku):
        groups.setdefault(product.linked_pool_id, []).append(product)
    result = []
    for linked_pool_id, products in list(groups.items())[:card_limit]:
        first = min(products, key=lambda p: p.sku)
        card = Card(
            CardIdentity(Marketplace.OZON, fixture_id("pool", linked_pool_id)), first.title,
            f"https://example.invalid/ozon/product/{first.sku}/", brand=first.brand,
        )
        variants = tuple(
            Variant(Marketplace.OZON, fixture_id("sku", p.sku), card.id, p.title,
                    external_product_id=str(p.sku), brand=p.brand,
                    model_name=p.model_name, color=p.color)
            for p in sorted(products, key=lambda p: p.sku)
        )
        reviews, exhausted = await collect_reviews(source, linked_pool_id, review_limit, max_pages)
        result.append(OzonCollection(card, variants, reviews, exhausted))
    return tuple(result)


async def collect_reviews(
    source: OzonSource, linked_pool_id: int, limit: int, max_pages: int,
) -> tuple[tuple[OzonReview, ...], bool]:
    if min(limit, max_pages) < 1:
        raise ValueError("Review limits must be positive")
    seen: dict[str, OzonReview] = {}
    cursors: set[str] = set()
    cursor = None
    for _ in range(max_pages):
        page = await source.review_page(linked_pool_id, cursor)
        for index, review in enumerate(page.items):
            previous = seen.get(review.id)
            if previous is not None:
                if previous != review:
                    raise OzonSourceError("Conflicting duplicate review")
                continue
            if seen and review.published_at > next(reversed(seen.values())).published_at:
                raise OzonSourceError("Source violated newest-first order")
            seen[review.id] = review
            if len(seen) == limit:
                exhausted = page.next_cursor is None and index == len(page.items) - 1
                return tuple(seen.values()), exhausted
        if page.next_cursor is None:
            return tuple(seen.values()), True
        if page.next_cursor in cursors:
            raise OzonSourceError("Repeated pagination cursor")
        cursors.add(page.next_cursor)
        cursor = page.next_cursor
    raise OzonSourceError("Page limit reached before required coverage")
'@
$files['src/reviewlens/marketplaces/ozon/adapter.py'] = @'
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Self

from reviewlens.marketplaces.ozon.identity import OzonSourceError
from reviewlens.marketplaces.ozon.schemas import OzonDataset, OzonProduct, OzonReview


@dataclass(frozen=True, slots=True)
class ReviewPage:
    items: tuple[OzonReview, ...]
    next_cursor: str | None


class OzonSource(Protocol):
    async def discover(self, query: str | None, sku: int | None) -> tuple[OzonProduct, ...]: ...
    async def review_page(self, linked_pool_id: int, cursor: str | None) -> ReviewPage: ...


class FixtureOzonSource:
    """Local synthetic contract, NOT a response schema of any Ozon endpoint."""

    def __init__(self, dataset: OzonDataset) -> None:
        self.dataset = dataset
        self.page_calls = 0

    @classmethod
    def from_file(cls, path: Path) -> Self:
        return cls(OzonDataset.model_validate_json(path.read_bytes()))

    async def discover(self, query: str | None, sku: int | None) -> tuple[OzonProduct, ...]:
        if (query is None) == (sku is None) or (query is not None and not query.strip()):
            raise OzonSourceError("Specify a nonempty query or one product ID")
        if sku is not None:
            ids = {p.linked_pool_id for p in self.dataset.products if p.sku == sku}
        else:
            needle = (query or "").strip().casefold()
            ids = {p.linked_pool_id for p in self.dataset.products if needle in p.title.casefold()}
        return tuple(p for p in self.dataset.products if p.linked_pool_id in ids)

    async def review_page(self, linked_pool_id: int, cursor: str | None) -> ReviewPage:
        self.page_calls += 1
        pool = next((p for p in self.dataset.pools if p.linked_pool_id == linked_pool_id), None)
        if pool is None:
            raise OzonSourceError("Unknown review pool")
        if cursor is None and not pool.pages:
            return ReviewPage((), None)
        if cursor is not None and not cursor.isdecimal():
            raise OzonSourceError("Invalid fixture cursor")
        index = int(cursor) if cursor is not None else 0
        if index >= len(pool.pages):
            raise OzonSourceError("Cursor outside fixture pages")
        next_cursor = str(index + 1) if index + 1 < len(pool.pages) else None
        return ReviewPage(pool.pages[index], next_cursor)
'@
$files['src/reviewlens/marketplaces/ozon/identity.py'] = @'
import re
from urllib.parse import urlsplit


class OzonSourceError(ValueError):
    """Synthetic source contract failed."""


def parse_product_url(url: str) -> int:
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc not in {"www.ozon.ru", "ozon.ru"}
            or parts.fragment):
        raise OzonSourceError("Expected an Ozon HTTPS product URL")
    # Only the supported canonical numeric or slug-ID path; no network resolution.
    match = re.fullmatch(r"/product/(?:[A-Za-z0-9_-]+-)?([1-9][0-9]*)/?", parts.path)
    if match is None:
        raise OzonSourceError("Unsupported product URL")
    return int(match.group(1))


def fixture_id(kind: str, value: int | str) -> str:
    return f"synthetic:ozon:{kind}:{value}"
'@
$files['src/reviewlens/marketplaces/ozon/schemas.py'] = @'
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OzonProduct(FixtureModel):
    """linked_pool_id is fixture metadata, not a documented live Ozon field."""

    sku: int = Field(gt=0, strict=True)
    linked_pool_id: int = Field(gt=0, strict=True)
    title: str = Field(min_length=1)
    model_name: str | None = None
    color: str | None = None
    brand: str | None = None


class OzonReview(FixtureModel):
    id: str = Field(min_length=1)
    sku: int | None = Field(default=None, gt=0, strict=True)
    rating: int = Field(ge=1, le=5, strict=True)
    text: str | None = None
    published_at: AwareDatetime
    photo_count: int | None = Field(default=None, ge=0, strict=True)


class OzonPool(FixtureModel):
    linked_pool_id: int = Field(gt=0, strict=True)
    pages: tuple[tuple[OzonReview, ...], ...]


class OzonDataset(FixtureModel):
    products: tuple[OzonProduct, ...]
    pools: tuple[OzonPool, ...]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        product_ids = {p.sku for p in self.products}
        pool_ids = {p.linked_pool_id for p in self.pools}
        if len(product_ids) != len(self.products) or len(pool_ids) != len(self.pools):
            raise ValueError("Duplicate product or pool identity")
        if pool_ids != {p.linked_pool_id for p in self.products}:
            raise ValueError("Every fixture pool must match a known Card")
        owners = {p.sku: p.linked_pool_id for p in self.products}
        seen: dict[str, int] = {}
        for pool in self.pools:
            for page in pool.pages:
                for review in page:
                    if review.sku in owners and owners[review.sku] != pool.linked_pool_id:
                        raise ValueError("Review points to another known Card")
                    if seen.setdefault(review.id, pool.linked_pool_id) != pool.linked_pool_id:
                        raise ValueError("Review identity occurs in different pools")
        return self
'@
$files['src/reviewlens/normalization/ozon_reviews.py'] = @'
import hashlib
import json
import re
import unicodedata

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import ReviewIdentity
from reviewlens.marketplaces.ozon.identity import fixture_id
from reviewlens.marketplaces.ozon.schemas import OzonReview


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_review(
    raw: OzonReview, card: Card, variants: tuple[Variant, ...], version: str,
) -> tuple[Review, ReviewRevision]:
    if card.identity.marketplace != Marketplace.OZON or any(
        v.marketplace != Marketplace.OZON or v.card_id != card.id for v in variants
    ):
        raise ValueError("Invalid Ozon card or variant membership")
    by_product = {v.external_product_id: v.id for v in variants}
    variant_id = by_product.get(str(raw.sku)) if raw.sku is not None else None
    normalized = None if raw.text is None else " ".join(
        unicodedata.normalize("NFKC", raw.text).split(),
    )
    lexical = None if normalized is None else " ".join(
        re.findall(r"\w+", normalized.casefold()),
    )
    payload = raw.model_dump(mode="json")
    content_hash = digest(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    review = Review(
        ReviewIdentity(Marketplace.OZON, fixture_id("review", raw.id)),
        card.id, variant_id=variant_id,
    )
    revision = ReviewRevision(
        review.id, 1, card.id, content_hash, version,
        variant_id_at_collection=variant_id, rating=raw.rating,
        text_original=raw.text, text_normalized=normalized, text_lexical=lexical,
        text_hash=digest(normalized) if normalized else None,
        published_at=raw.published_at, photo_count=raw.photo_count,
        has_photo=None if raw.photo_count is None else raw.photo_count > 0,
    )
    return review, revision
'@
$files['src/reviewlens/storage/ozon_demo.py'] = @'
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, text

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import CacheDecision, CachePolicy, Coverage
from reviewlens.collectors.ozon import OzonCollection
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import utc_now
from reviewlens.normalization.ozon_reviews import normalize_review
from reviewlens.storage.database import create_database_engine
from reviewlens.storage.locks import lock_scope
from reviewlens.storage.models.schema import reviews
from reviewlens.storage.session import session_factory
from reviewlens.storage.unit_of_work import SqlUnitOfWork


async def smoke_ozon_storage(root: Path, collections: tuple[OzonCollection, ...]) -> None:
    """Exercise existing repositories on the isolated test DB; always roll back."""
    settings = load_settings(root)
    engine = create_database_engine(root, target="test")
    try:
        async with SqlUnitOfWork(session_factory(engine)) as uow:
            actual_db = (await uow.session.execute(text("SELECT current_database()"))).scalar_one()
            if actual_db != settings.database.test_name or not actual_db.endswith("_test"):
                raise RuntimeError("Refusing to write outside test database")
            for batch in collections:
                scope_key = batch.card.identity.external_card_id
                await lock_scope(uow.session, scope_key)
                card = await uow.cards.upsert(batch.card)
                variants = await uow.variants.upsert_many(tuple(
                    replace(v, card_id=card.id) for v in batch.variants
                ))
                items = tuple(normalize_review(
                    raw, card, variants, settings.app.normalization_version,
                ) for raw in batch.reviews)
                await uow.reviews.upsert_many(items)
                repeated = await uow.reviews.upsert_many(items)
                if repeated.unchanged != len(items):
                    raise RuntimeError("Review idempotency check failed")
                external_ids = tuple(r.identity.external_review_id for r, _ in items)
                stored = (await uow.session.execute(select(
                    reviews.c.external_review_id, reviews.c.id,
                ).where(reviews.c.marketplace == "ozon", reviews.c.card_id == card.id,
                        reviews.c.external_review_id.in_(external_ids)))).all()
                ids = dict(stored)
                scope = await uow.collection.ensure_scope("ozon", scope_key, card.id)
                key = build_coverage_key({
                    "source": "synthetic", "scope": scope_key, "sort": "newest",
                    "version": settings.ozon.adapter_version,
                })
                state = await uow.collection.ensure_state(scope, key, "newest")
                now = utc_now()
                coverage = Coverage(now, len(items), batch.exhausted, True)
                dates = tuple(r.published_at for r in batch.reviews)
                checkpoint = Checkpoint(
                    state, "restart", None, max(dates, default=None),
                    min(dates, default=None), external_ids[:1] + external_ids[-1:]
                    if len(external_ids) > 1 else external_ids, now,
                )
                await uow.collection.save(
                    state, coverage, tuple(ids[k] for k in external_ids), checkpoint,
                )
                cached = await uow.collection.get(state)
                if cached != coverage or await uow.collection.checkpoint(state) != checkpoint:
                    raise RuntimeError("OZON coverage persistence check failed")
                decision = CachePolicy.evaluate(
                    CacheMode.AUTO, cached, limit=max(1, len(items)),
                    ttl=timedelta(hours=settings.cache.reviews_ttl_hours), now=now,
                )
                if decision != CacheDecision.HIT:
                    raise RuntimeError("Expected fresh OZON coverage")
            await uow.session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            # No commit: SqlUnitOfWork rolls back on exit, including synthetic data.
    finally:
        await engine.dispose()
'@
$files['tests/fixtures/ozon/synthetic.json'] = @'
{
  "products": [
    {"sku": 930001, "linked_pool_id": 830001, "title": "Demo speakers A black", "model_name": "A", "color": "black", "brand": "Demo"},
    {"sku": 930002, "linked_pool_id": 830001, "title": "Demo speakers A white", "model_name": "A", "color": "white", "brand": "Demo"},
    {"sku": 930003, "linked_pool_id": 830001, "title": "Demo speakers B black", "model_name": "B", "color": "black", "brand": "Demo"},
    {"sku": 930004, "linked_pool_id": 830002, "title": "Demo speakers C", "model_name": "C", "brand": "Demo"}
  ],
  "pools": [
    {"linked_pool_id": 830001, "pages": [
      [{"id": "r1", "sku": 930001, "rating": 5, "text": "  Great   audio!  ", "published_at": "2026-01-04T12:00:00Z", "photo_count": 0},
       {"id": "r2", "sku": 930002, "rating": 4, "text": "Good audio", "published_at": "2026-01-03T12:00:00Z"}],
      [{"id": "r2", "sku": 930002, "rating": 4, "text": "Good audio", "published_at": "2026-01-03T12:00:00Z"},
       {"id": "r3", "sku": 930003, "rating": 2, "text": "Different model", "published_at": "2026-01-02T12:00:00Z"},
       {"id": "r4", "rating": 5, "text": null, "published_at": "2026-01-01T12:00:00Z"}]
    ]},
    {"linked_pool_id": 830002, "pages": []}
  ]
}
'@
$files['tests/integration/test_ozon_storage.py'] = @'
import asyncio
import os
from pathlib import Path

import pytest

from reviewlens.collectors.ozon import collect_ozon
from reviewlens.marketplaces.ozon.adapter import FixtureOzonSource
from reviewlens.storage.ozon_demo import smoke_ozon_storage


async def _check_storage() -> None:
    root = Path(__file__).resolve().parents[2]
    source = FixtureOzonSource.from_file(root / "tests/fixtures/ozon/synthetic.json")
    batches = await collect_ozon(source, query="Demo speakers", sku=None,
                                 card_limit=10, review_limit=10, max_pages=5)
    await smoke_ozon_storage(root, batches)


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
def test_ozon_storage() -> None:
    asyncio.run(_check_storage(), loop_factory=asyncio.SelectorEventLoop)
'@
$files['tests/unit/test_ozon_collection.py'] = @'
from pathlib import Path

import pytest
from pydantic import ValidationError

from reviewlens.collectors.ozon import collect_reviews, collect_ozon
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
'@

# Preflight all paths before writing. Preserve all nonempty modified files.
$conflicts = @()
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path $Root $entry.Key
    if (Test-Path -LiteralPath $path) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            $conflicts += $entry.Key
            continue
        }
        $old = [System.IO.File]::ReadAllText($path)
        $oldNorm = ($old -replace '\r\n?', "`n") -replace '\n+\z', ''
        $newNorm = ($entry.Value -replace '\r\n?', "`n") -replace '\n+\z', ''
        if (-not [string]::IsNullOrWhiteSpace($old) -and $oldNorm -cne $newNorm) {
            $conflicts += $entry.Key
        }
    }
}
if ($conflicts.Count -gt 0) {
    throw ('Existing nonempty files differ; no files written: ' + ($conflicts -join ', '))
}
$written = 0
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path $Root $entry.Key
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        $old = [System.IO.File]::ReadAllText($path)
        if (-not [string]::IsNullOrWhiteSpace($old)) {
            Write-Host "UNCHANGED $($entry.Key)"
            continue
        }
    }
    $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path)
    [System.IO.File]::WriteAllText($path, (($entry.Value -replace '\r\n?', "`n") + "`n"), $utf8)
    $written++
    Write-Host "WRITTEN $($entry.Key)"
}
Write-Host "STAGE 5A FILES READY ($written written)"
if (-not $SkipChecks) {
    Push-Location -LiteralPath $Root
    try {
        & $python -m reviewlens doctor
        if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
        & $python -m pytest tests/unit -q
        if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
        & $python -m ruff check src tests migrations
        if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
        & $python -m reviewlens.cli.ozon --query speakers --analyze
        if ($LASTEXITCODE -ne 0) { throw 'Ozon fixture analysis failed.' }
        & $python -m reviewlens.cli.ozon --url https://www.ozon.ru/product/demo-speaker-930002/ --reviews 2
        if ($LASTEXITCODE -ne 0) { throw 'Ozon URL demo failed.' }
        Write-Host 'STAGE 5A LOCAL CHECKS OK' -ForegroundColor Green
    } finally { Pop-Location }
}
