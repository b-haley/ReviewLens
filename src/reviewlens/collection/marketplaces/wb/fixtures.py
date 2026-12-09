"""Reproducible, entirely artificial WB showcase."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from reviewlens.collection.marketplaces.wb.fixture_collector import WbCollection
from reviewlens.collection.marketplaces.wb.schemas import WbReview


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
