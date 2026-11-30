# ReviewLens stage 3A: synthetic Wildberries adapter and isolated storage smoke.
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
foreach ($required in @('src/reviewlens/config/loader.py', 'src/reviewlens/storage/unit_of_work.py', 'src/reviewlens/storage/repositories/cache.py', 'config/marketplaces/wb.yaml', '.gitignore')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $required) -PathType Leaf)) {
        throw "Required stage 1/2 file missing: $required"
    }
}
if (-not $SkipChecks -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Local .venv missing.'
}
$files = [ordered]@{}
$files['src/reviewlens/cli/wb.py'] = @'
import argparse
import asyncio
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from reviewlens.collectors.wb import collect_wb
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CardSort, ReviewSort
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.marketplaces.wb.identity import WbSourceError, parse_product_url
from reviewlens.normalization.wb_reviews import normalize_review


async def run(args: argparse.Namespace) -> None:
    root = args.root.resolve()
    settings = load_settings(root)
    if not settings.wb.enabled or settings.wb.source.mode != "synthetic":
        raise WbSourceError("WB demo requires enabled synthetic mode; live is not implemented")
    limits = settings.collection.limits
    card_limit = limits.default_cards if args.cards is None else args.cards
    review_limit = limits.default_reviews if args.reviews is None else args.reviews
    if not 1 <= card_limit <= limits.max_cards or not 1 <= review_limit <= limits.max_reviews:
        raise WbSourceError("Requested limits exceed collection configuration")
    sorting = settings.collection.sorting
    if (sorting.default_review_sort != ReviewSort.NEWEST
            or sorting.default_card_sort != CardSort.RELEVANCE):
        raise WbSourceError("Synthetic demo supports relevance/newest only")
    fixture = root / "tests/fixtures/wb/synthetic.json"
    source = FixtureWbSource.from_file(fixture)
    batches = await collect_wb(
        source, query=None if args.url is not None else (
            args.query if args.query is not None else "Demo headphones"
        ),
        nm_id=parse_product_url(args.url) if args.url is not None else None,
        card_limit=card_limit, review_limit=review_limit,
        max_pages=settings.collection.pagination.max_pages_per_scope,
    )
    print("SOURCE: SYNTHETIC (no WB network access)")
    for batch in batches:
        items = tuple(normalize_review(
            raw, batch.card, batch.variants, settings.app.normalization_version,
        ) for raw in batch.reviews)
        unknown = sum(review.variant_id is None for review, _ in items)
        print(f"CARD {batch.card.identity.external_card_id}: "
              f"variants={len(batch.variants)} reviews={len(items)} "
              f"unknown_variant={unknown} exhausted={batch.exhausted}")
    print(f"CARDS: {len(batches)}; PAGES: {source.page_calls}")
    if args.db_test:
        if not batches:
            raise WbSourceError("DB smoke requires at least one fixture Card")
        from reviewlens.storage.wb_demo import smoke_wb_storage

        await smoke_wb_storage(root, batches)
        print("WB STORAGE SMOKE OK (test database; rollback)")
    print("WB DEMO OK")


def main() -> int:
    parser = argparse.ArgumentParser(description="ReviewLens WB synthetic adapter demo")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    selector = parser.add_mutually_exclusive_group()
    selector.add_argument("--query")
    selector.add_argument("--url")
    parser.add_argument("--cards", type=int)
    parser.add_argument("--reviews", type=int)
    parser.add_argument("--db-test", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except (ConfigurationError, WbSourceError) as exc:
        print(f"WB DEMO ERROR: {exc}")
        return 1
    except (OSError, SQLAlchemyError, RuntimeError, ValueError):
        print("WB DEMO ERROR: check synthetic source, config, limits and test DB setup")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'@
$files['src/reviewlens/collectors/wb.py'] = @'
from dataclasses import dataclass

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity
from reviewlens.marketplaces.wb.adapter import WbSource
from reviewlens.marketplaces.wb.identity import WbSourceError, fixture_id
from reviewlens.marketplaces.wb.schemas import WbProduct, WbReview


@dataclass(frozen=True, slots=True)
class WbCollection:
    card: Card
    variants: tuple[Variant, ...]
    reviews: tuple[WbReview, ...]
    exhausted: bool


async def collect_wb(
    source: WbSource, *, query: str | None, nm_id: int | None,
    card_limit: int, review_limit: int, max_pages: int,
) -> tuple[WbCollection, ...]:
    if min(card_limit, review_limit, max_pages) < 1:
        raise ValueError("Collection limits must be positive")
    groups: dict[int, list[WbProduct]] = {}
    for product in await source.discover(query, nm_id):
        groups.setdefault(product.imt_id, []).append(product)
    result = []
    for imt_id, products in list(groups.items())[:card_limit]:
        first = min(products, key=lambda p: p.nm_id)
        card = Card(
            CardIdentity(Marketplace.WB, fixture_id("imt", imt_id)), first.title,
            f"https://example.invalid/wb/catalog/{first.nm_id}/detail.aspx", brand=first.brand,
        )
        variants = tuple(
            Variant(Marketplace.WB, fixture_id("nm", p.nm_id), card.id, p.title,
                    external_product_id=str(p.nm_id), brand=p.brand,
                    model_name=p.model_name, color=p.color)
            for p in sorted(products, key=lambda p: p.nm_id)
        )
        reviews, exhausted = await collect_reviews(source, imt_id, review_limit, max_pages)
        result.append(WbCollection(card, variants, reviews, exhausted))
    return tuple(result)


async def collect_reviews(
    source: WbSource, imt_id: int, limit: int, max_pages: int,
) -> tuple[tuple[WbReview, ...], bool]:
    if min(limit, max_pages) < 1:
        raise ValueError("Review limits must be positive")
    seen: dict[str, WbReview] = {}
    cursors: set[str] = set()
    cursor = None
    for _ in range(max_pages):
        page = await source.review_page(imt_id, cursor)
        for index, review in enumerate(page.items):
            previous = seen.get(review.id)
            if previous is not None:
                if previous != review:
                    raise WbSourceError("Conflicting duplicate review")
                continue
            if seen and review.published_at > next(reversed(seen.values())).published_at:
                raise WbSourceError("Source violated newest-first order")
            seen[review.id] = review
            if len(seen) == limit:
                exhausted = page.next_cursor is None and index == len(page.items) - 1
                return tuple(seen.values()), exhausted
        if page.next_cursor is None:
            return tuple(seen.values()), True
        if page.next_cursor in cursors:
            raise WbSourceError("Repeated pagination cursor")
        cursors.add(page.next_cursor)
        cursor = page.next_cursor
    raise WbSourceError("Page limit reached before required coverage")
'@
$files['src/reviewlens/marketplaces/wb/adapter.py'] = @'
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Self

from reviewlens.marketplaces.wb.identity import WbSourceError
from reviewlens.marketplaces.wb.schemas import WbDataset, WbProduct, WbReview


@dataclass(frozen=True, slots=True)
class ReviewPage:
    items: tuple[WbReview, ...]
    next_cursor: str | None


class WbSource(Protocol):
    async def discover(self, query: str | None, nm_id: int | None) -> tuple[WbProduct, ...]: ...
    async def review_page(self, imt_id: int, cursor: str | None) -> ReviewPage: ...


class FixtureWbSource:
    """Local synthetic contract, NOT the response schema of a WB endpoint."""

    def __init__(self, dataset: WbDataset) -> None:
        self.dataset = dataset
        self.page_calls = 0

    @classmethod
    def from_file(cls, path: Path) -> Self:
        return cls(WbDataset.model_validate_json(path.read_bytes()))

    async def discover(self, query: str | None, nm_id: int | None) -> tuple[WbProduct, ...]:
        if (query is None) == (nm_id is None) or (query is not None and not query.strip()):
            raise WbSourceError("Specify a nonempty query or one product ID")
        if nm_id is not None:
            ids = {p.imt_id for p in self.dataset.products if p.nm_id == nm_id}
        else:
            needle = (query or "").strip().casefold()
            ids = {p.imt_id for p in self.dataset.products if needle in p.title.casefold()}
        return tuple(p for p in self.dataset.products if p.imt_id in ids)

    async def review_page(self, imt_id: int, cursor: str | None) -> ReviewPage:
        self.page_calls += 1
        pool = next((p for p in self.dataset.pools if p.imt_id == imt_id), None)
        if pool is None:
            raise WbSourceError("Unknown review pool")
        if cursor is None and not pool.pages:
            return ReviewPage((), None)
        if cursor is not None and not cursor.isdecimal():
            raise WbSourceError("Invalid fixture cursor")
        index = int(cursor) if cursor is not None else 0
        if index >= len(pool.pages):
            raise WbSourceError("Cursor outside fixture pages")
        next_cursor = str(index + 1) if index + 1 < len(pool.pages) else None
        return ReviewPage(pool.pages[index], next_cursor)
'@
$files['src/reviewlens/marketplaces/wb/identity.py'] = @'
import re
from urllib.parse import urlsplit


class WbSourceError(ValueError):
    """Source contract failed; never silently replace missing data."""


def parse_product_url(url: str) -> int:
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc not in {
        "www.wildberries.ru", "wildberries.ru",
    } or parts.fragment):
        raise WbSourceError("Expected a Wildberries HTTPS product URL")
    match = re.fullmatch(r"/catalog/([1-9][0-9]*)/detail\.aspx/?", parts.path)
    if match is None:
        raise WbSourceError("Unsupported product URL")
    return int(match.group(1))


def fixture_id(kind: str, value: int | str) -> str:
    return f"synthetic:wb:{kind}:{value}"
'@
$files['src/reviewlens/marketplaces/wb/schemas.py'] = @'
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WbProduct(FixtureModel):
    nm_id: int = Field(gt=0, strict=True)
    imt_id: int = Field(gt=0, strict=True)
    title: str = Field(min_length=1)
    model_name: str | None = None
    color: str | None = None
    brand: str | None = None


class WbReview(FixtureModel):
    id: str = Field(min_length=1)
    nm_id: int | None = Field(default=None, gt=0, strict=True)
    rating: int = Field(ge=1, le=5, strict=True)
    text: str | None = None
    published_at: AwareDatetime
    photo_count: int | None = Field(default=None, ge=0, strict=True)


class WbPool(FixtureModel):
    imt_id: int = Field(gt=0, strict=True)
    pages: tuple[tuple[WbReview, ...], ...]


class WbDataset(FixtureModel):
    products: tuple[WbProduct, ...]
    pools: tuple[WbPool, ...]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        product_ids = {p.nm_id for p in self.products}
        pool_ids = {p.imt_id for p in self.pools}
        if len(product_ids) != len(self.products) or len(pool_ids) != len(self.pools):
            raise ValueError("Duplicate product or pool identity")
        if pool_ids != {p.imt_id for p in self.products}:
            raise ValueError("Every fixture pool must match a known Card")
        owners = {p.nm_id: p.imt_id for p in self.products}
        seen: dict[str, int] = {}
        for pool in self.pools:
            for page in pool.pages:
                for review in page:
                    if review.nm_id in owners and owners[review.nm_id] != pool.imt_id:
                        raise ValueError("Review points to another known Card")
                    if seen.setdefault(review.id, pool.imt_id) != pool.imt_id:
                        raise ValueError("Review identity occurs in different pools")
        return self
'@
$files['src/reviewlens/normalization/wb_reviews.py'] = @'
import hashlib
import json
import re
import unicodedata

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import ReviewIdentity
from reviewlens.marketplaces.wb.identity import fixture_id
from reviewlens.marketplaces.wb.schemas import WbReview


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_review(
    raw: WbReview, card: Card, variants: tuple[Variant, ...], version: str,
) -> tuple[Review, ReviewRevision]:
    by_product = {v.external_product_id: v.id for v in variants}
    variant_id = by_product.get(str(raw.nm_id)) if raw.nm_id is not None else None
    normalized = None if raw.text is None else " ".join(
        unicodedata.normalize("NFKC", raw.text).split(),
    )
    lexical = None if normalized is None else " ".join(
        re.findall(r"\w+", normalized.casefold()),
    )
    payload = raw.model_dump(mode="json")
    content_hash = digest(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    review = Review(
        ReviewIdentity(Marketplace.WB, fixture_id("review", raw.id)),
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
$files['src/reviewlens/storage/wb_demo.py'] = @'
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, text

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import CacheDecision, CachePolicy, Coverage
from reviewlens.collectors.wb import WbCollection
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import utc_now
from reviewlens.normalization.wb_reviews import normalize_review
from reviewlens.storage.database import create_database_engine
from reviewlens.storage.locks import lock_scope
from reviewlens.storage.models.schema import reviews
from reviewlens.storage.session import session_factory
from reviewlens.storage.unit_of_work import SqlUnitOfWork


async def smoke_wb_storage(root: Path, collections: tuple[WbCollection, ...]) -> None:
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
                ).where(reviews.c.marketplace == "wb", reviews.c.card_id == card.id,
                        reviews.c.external_review_id.in_(external_ids)))).all()
                ids = dict(stored)
                scope = await uow.collection.ensure_scope("wb", scope_key, card.id)
                key = build_coverage_key({
                    "source": "synthetic", "scope": scope_key, "sort": "newest",
                    "version": settings.wb.adapter_version,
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
                    raise RuntimeError("WB coverage persistence check failed")
                decision = CachePolicy.evaluate(
                    CacheMode.AUTO, cached, limit=max(1, len(items)),
                    ttl=timedelta(hours=settings.cache.reviews_ttl_hours), now=now,
                )
                if decision != CacheDecision.HIT:
                    raise RuntimeError("Expected fresh WB coverage")
            await uow.session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            # No commit: SqlUnitOfWork rolls back on exit, including synthetic data.
    finally:
        await engine.dispose()
'@
$files['tests/fixtures/wb/synthetic.json'] = @'
{
  "products": [
    {"nm_id": 910001, "imt_id": 810001, "title": "Demo headphones A black", "model_name": "A", "color": "black", "brand": "Demo"},
    {"nm_id": 910002, "imt_id": 810001, "title": "Demo headphones A white", "model_name": "A", "color": "white", "brand": "Demo"},
    {"nm_id": 910003, "imt_id": 810001, "title": "Demo headphones B black", "model_name": "B", "color": "black", "brand": "Demo"},
    {"nm_id": 910004, "imt_id": 810002, "title": "Demo headphones C", "model_name": "C", "brand": "Demo"}
  ],
  "pools": [
    {"imt_id": 810001, "pages": [
      [{"id": "r1", "nm_id": 910001, "rating": 5, "text": "  Great   sound!  ", "published_at": "2026-01-04T12:00:00Z", "photo_count": 0},
       {"id": "r2", "nm_id": 910002, "rating": 4, "text": "Good sound", "published_at": "2026-01-03T12:00:00Z"}],
      [{"id": "r2", "nm_id": 910002, "rating": 4, "text": "Good sound", "published_at": "2026-01-03T12:00:00Z"},
       {"id": "r3", "nm_id": 910003, "rating": 2, "text": "Different model", "published_at": "2026-01-02T12:00:00Z"},
       {"id": "r4", "rating": 5, "text": null, "published_at": "2026-01-01T12:00:00Z"}]
    ]},
    {"imt_id": 810002, "pages": []}
  ]
}
'@
$files['tests/integration/test_wb_storage.py'] = @'
import os
from pathlib import Path

import pytest

from reviewlens.collectors.wb import collect_wb
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.storage.wb_demo import smoke_wb_storage


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
@pytest.mark.asyncio
async def test_wb_storage() -> None:
    root = Path(__file__).resolve().parents[2]
    source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
    batches = await collect_wb(source, query="Demo headphones", nm_id=None,
                               card_limit=10, review_limit=10, max_pages=5)
    await smoke_wb_storage(root, batches)
'@
$files['tests/unit/test_wb_collection.py'] = @'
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
Write-Host "STAGE 3A FILES READY ($written written)"
if (-not $SkipChecks) {
    Push-Location -LiteralPath $Root
    try {
        & $python -m reviewlens doctor
        if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
        & $python -m pytest tests/unit -q
        if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
        & $python -m ruff check src tests migrations
        if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
        & $python -m reviewlens.cli.wb
        if ($LASTEXITCODE -ne 0) { throw 'WB synthetic demo failed.' }
        Write-Host 'STAGE 3A LOCAL CHECKS OK' -ForegroundColor Green
    } finally { Pop-Location }
}
