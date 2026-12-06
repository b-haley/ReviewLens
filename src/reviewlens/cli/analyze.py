import argparse
import asyncio
import json
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.collectors.wb import WbCollection, collect_wb
from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import load_settings
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.marketplaces.wb.schemas import WbReview
from reviewlens.normalization.wb_reviews import normalize_review
from reviewlens.scoring.statistical import analyze_card


def showcase(batch: WbCollection) -> WbCollection:
    # Entirely artificial fixture; demonstrates known repeated text and burst patterns.
    variant = batch.variants[0]
    nm_id = int(variant.external_product_id or "0")
    start = datetime(2026, 1, 1, 12, tzinfo=UTC)
    reviews = tuple(WbReview(id=f"stage4-showcase-{i}", nm_id=nm_id, rating=5,
                            text="Synthetic repeated review pattern for analysis testing only",
                            published_at=start + timedelta(days=10 if i >= 30 else i), photo_count=0)
                    for i in range(60))
    return replace(batch, reviews=reviews, exhausted=True)


async def run(args: argparse.Namespace) -> None:
    root = args.root.resolve()
    settings = load_settings(root)
    if not settings.wb.enabled or settings.wb.source.mode != "synthetic":
        raise ValueError("Only the enabled synthetic WB source is supported")
    source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
    limits = settings.collection.limits
    batches = await collect_wb(source, query=args.query, nm_id=None,
                               card_limit=limits.default_cards, review_limit=limits.default_reviews,
                               max_pages=settings.collection.pagination.max_pages_per_scope)
    if args.showcase:
        if not batches or not batches[0].variants:
            raise ValueError("Showcase requires a fixture card")
        batches = (showcase(batches[0]),)
    result = []
    embeddings = EmbeddingService(root, settings) if settings.semantic.enabled else None
    for batch in batches:
        revisions = tuple(normalize_review(raw, batch.card, batch.variants,
                                           settings.app.normalization_version)[1] for raw in batch.reviews)
        result.append(asdict(analyze_card(batch.card, batch.variants, revisions, settings,
                                         exhausted=batch.exhausted, min_reviews=limits.default_min_reviews,
                                         embeddings=embeddings)))
    method = "statistical-semantic-v1" if settings.semantic.enabled else "statistical-v1"
    print(json.dumps({"source": "synthetic", "method": method,
                      "algorithm_version": settings.app.algorithm_version,
                      "analysis_config_hash": build_analysis_config_hash(settings),
                      "score_is_probability": False, "cards": result}, indent=2, allow_nan=False))


def main() -> int:
    parser = argparse.ArgumentParser(description="ReviewLens statistical analysis (synthetic only)")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--query", default="headphones")
    parser.add_argument("--showcase", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except (ConfigurationError, OSError, ValueError, ZoneInfoNotFoundError) as exc:
        print(f"ANALYSIS ERROR: {type(exc).__name__}; check configuration and fixtures")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
