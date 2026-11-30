import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from reviewlens.analysis.semantic.embedding_service import EmbeddingService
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
    embeddings = (EmbeddingService(root, settings)
                  if args.analyze and settings.semantic.enabled else None)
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
                exhausted=batch.exhausted, min_reviews=limits.default_min_reviews, embeddings=embeddings,
            )))
    print(f"CARDS: {len(batches)}; PAGES: {source.page_calls}")
    if args.analyze:
        method = "statistical-semantic-v1" if settings.semantic.enabled else "statistical-v1"
        print(json.dumps({"source": "synthetic", "marketplace": "ozon", "method": method,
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
