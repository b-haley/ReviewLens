from dataclasses import replace
from pathlib import Path
from shutil import copytree
from uuid import uuid4

import numpy as np
import pytest

from reviewlens.analysis.semantic.clustering import cluster_sizes, semantic_features
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.enums import Marketplace
from reviewlens.ui.service import AnalysisRequest, analyze_request


class FakeEncoder:
    def __init__(self) -> None:
        self.calls = []

    def encode(self, sentences, **kwargs):
        self.calls.extend(sentences)
        return np.array([[0.0, 1.0] if "different" in text else [1.0, 0.0]
                         for text in sentences])


def settings_for_test(root: Path) -> Settings:
    settings = load_settings(root)
    semantic = settings.semantic.model_copy(update={
        "enabled": True,
        "model": settings.semantic.model.model_copy(update={"dimensions": 2, "batch_size": 2}),
    })
    return settings.model_copy(update={"semantic": semantic})


def revisions(*texts: str) -> tuple[ReviewRevision, ...]:
    card = uuid4()
    return tuple(ReviewRevision(uuid4(), 1, card, "hash", "0.1.0",
                                text_normalized=t, text_lexical=t) for t in texts)


def test_complete_linkage_does_not_chain() -> None:
    angles = np.radians([0, 20, 40])
    vectors = np.stack([np.cos(angles), np.sin(angles)], axis=1)
    assert cluster_sizes(vectors, threshold=0.9, min_size=3) == ()
    assert cluster_sizes(vectors, threshold=0.9, min_size=2) == (2,)


def test_semantic_features_and_cache(config_root: Path) -> None:
    fake = FakeEncoder()
    service = EmbeddingService(config_root, settings_for_test(config_root), encoder=fake)
    text = "one synthetic text with enough tokens"
    rows = revisions(text, text, "similar synthetic text with enough tokens",
                     "different synthetic text with enough tokens", "short")
    features = semantic_features(rows, service)
    assert features["semantic_cluster_ratio"].value == 0.75
    assert features["semantic_cluster_count"].value == 1
    assert len(fake.calls) == 3
    assert semantic_features(rows, service) == features
    assert len(fake.calls) == 3


def test_missing_and_over_limit(config_root: Path) -> None:
    fake = FakeEncoder()
    settings = settings_for_test(config_root)
    semantic = settings.semantic.model_copy(update={
        "limits": settings.semantic.limits.model_copy(update={"max_reviews": 3}),
    })
    service = EmbeddingService(config_root, settings.model_copy(update={"semantic": semantic}), encoder=fake)
    row, = revisions("one synthetic text with enough tokens")
    assert semantic_features((row,), service)["semantic_cluster_ratio"].value is None
    rows = tuple(replace(row, review_id=uuid4()) for _ in range(4))
    assert semantic_features(rows, service)["semantic_cluster_ratio"].value is None
    assert not fake.calls


def test_non_finite_rejected(config_root: Path) -> None:
    class BadEncoder:
        def encode(self, sentences, **kwargs):
            return np.array([[float("nan"), 1.0] for _ in sentences])

    service = EmbeddingService(config_root, settings_for_test(config_root), encoder=BadEncoder())
    with pytest.raises(ValueError, match="Invalid semantic embedding"):
        service.vectors(["text"])


def test_zero_norm_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid embedding norm"):
        cluster_sizes(np.zeros((3, 2)), threshold=0.88, min_size=3)


@pytest.mark.asyncio
async def test_desktop_semantic_integration(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    copytree(Path(__file__).resolve().parents[1] / "fixtures", config_root / "tests/fixtures")
    fake = FakeEncoder()
    monkeypatch.setattr("reviewlens.analysis.semantic.embedding_service.load_model",
                        lambda root, settings: fake)
    result = await analyze_request(
        config_root, AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60, True),
        settings=settings_for_test(config_root),
    )
    group, empty_group = result.cards[0].result.groups
    assert group.features["semantic_cluster_ratio"].value == 1
    assert empty_group.features["semantic_cluster_ratio"].value is None
    assert group.score == pytest.approx(100 * 0.85 / 0.95)
    # Topic prototypes are also encoded; the repeated review must still be encoded once.
    from reviewlens.ui.content_metrics import _TOPICS

    anchors = [phrase for positive, negative in _TOPICS for phrase in (*positive, *negative)]
    review = "Synthetic repeated review pattern for analysis testing only"
    assert fake.calls.count(review) == 1
    assert sorted(fake.calls) == sorted({review, *anchors})
    assert result.cards[0].content_metrics.method == "rules_and_embeddings"
