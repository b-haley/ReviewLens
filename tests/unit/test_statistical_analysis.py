import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from reviewlens.analysis.statistical import extract_features, near_members
from reviewlens.cli.analyze import showcase
from reviewlens.collectors.wb import WbCollection, collect_wb
from reviewlens.config.loader import load_settings
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.normalization.wb_reviews import normalize_review
from reviewlens.scoring.statistical import CardScore, analyze_card


@pytest.fixture
def batch() -> WbCollection:
    source = FixtureWbSource.from_file(Path(__file__).resolve().parents[1] / "fixtures/wb/synthetic.json")
    return asyncio.run(collect_wb(source, query="headphones", nm_id=None,
                                  card_limit=1, review_limit=100, max_pages=10))[0]


def calculate(batch: WbCollection, root: Path) -> CardScore:
    settings = load_settings(root)
    revisions = tuple(normalize_review(r, batch.card, batch.variants,
                                       settings.app.normalization_version)[1] for r in batch.reviews)
    return analyze_card(batch.card, batch.variants, revisions, settings, exhausted=batch.exhausted,
                        min_reviews=settings.collection.limits.default_min_reviews)


def test_model_split_and_unknown(batch: WbCollection, config_root: Path) -> None:
    result = calculate(batch, config_root)
    assert [g.sample_size for g in result.groups] == [2, 1]
    assert result.unknown_reviews == 1
    assert result.score is None
    assert all(g.reason == "insufficient_reviews" for g in result.groups)


def test_showcase_score_and_evidence(batch: WbCollection, config_root: Path) -> None:
    result = calculate(showcase(batch), config_root)
    group = result.groups[0]
    assert group.sample_size == 60
    assert group.features["exact_duplicate_ratio"].value == 1
    assert group.features["burst_strength"].value == 30
    assert group.features["duplicate_burst_ratio"].numerator == 31
    assert group.features["repeat_author_ratio"].value is None
    assert result.score == pytest.approx(100 * 0.85 / 0.95)
    assert group.confidence == pytest.approx(0.6 * (0.75 + 0.2 * 58 / 60))


def test_partial_history_not_temporal(batch: WbCollection, config_root: Path) -> None:
    result = calculate(replace(showcase(batch), exhausted=False), config_root)
    group = result.groups[0]
    assert group.features["burst_strength"].value is None
    assert group.features["burst_ratio"].value is None
    assert group.features["duplicate_burst_ratio"].value is None
    assert group.score == pytest.approx(80.0)


def test_no_reviews(batch: WbCollection, config_root: Path) -> None:
    result = calculate(replace(batch, reviews=()), config_root)
    assert result.score is None
    assert result.unknown_reviews == 0
    assert all(g.confidence == 0 for g in result.groups)


def test_duplicate_revision_rejected(batch: WbCollection, config_root: Path) -> None:
    settings = load_settings(config_root)
    revision = normalize_review(batch.reviews[0], batch.card, batch.variants,
                                settings.app.normalization_version)[1]
    with pytest.raises(ValueError, match="duplicate review"):
        analyze_card(batch.card, batch.variants, (revision, revision), settings, exhausted=True, min_reviews=1)


def test_missing_fields_not_zero(batch: WbCollection, config_root: Path) -> None:
    settings = load_settings(config_root)
    revision = normalize_review(batch.reviews[0], batch.card, batch.variants,
                                settings.app.normalization_version)[1]
    revision = replace(revision, rating=None, text_lexical=None, published_at=None, has_photo=None)
    features = extract_features((revision,), settings.analysis, exhausted=True, burst_threshold=3.5)
    assert all(feature.value is None for feature in features.values())


def test_near_matches_are_verified(config_root: Path) -> None:
    config = load_settings(config_root).analysis.near_duplicates.model_copy(
        update={"max_hamming_distance": 64, "jaccard_threshold": 0.7},
    )
    texts = {"synthetic example repeated text for analysis": [0],
             "synthetic example repeated text for analysis today": [1],
             "completely unrelated string about oranges and pears": [2]}
    assert near_members(texts, config) == {0, 1}
