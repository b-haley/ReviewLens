import argparse
import asyncio
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from reviewlens.collection.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.collection.marketplaces.wb.fixture_collector import collect_wb
from reviewlens.collection.marketplaces.wb.identity import (
    WbSourceError,
    parse_product_url,
)
from reviewlens.collection.marketplaces.wb.normalization import normalize_review
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CardSort, ReviewSort
from reviewlens.domain.exceptions import ConfigurationError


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
