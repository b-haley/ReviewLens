import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

from reviewlens.analysis.engine import analyze_sample
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.collection.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.collection.marketplaces.wb.fixture_collector import collect_wb
from reviewlens.collection.marketplaces.wb.fixtures import showcase
from reviewlens.collection.marketplaces.wb.normalization import normalize_review
from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import load_settings
from reviewlens.domain.exceptions import ConfigurationError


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
        computed = await analyze_sample(batch.card, batch.variants, revisions, settings,
                                        exhausted=batch.exhausted, live=False, all_reviews=False,
                                        embeddings=embeddings)
        result.append(asdict(computed.score))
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
