from dataclasses import dataclass

from reviewlens.analysis.semantic.clustering import semantic_features
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.analysis.statistical import Feature, extract_features
from reviewlens.config.schemas import Settings
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.grouping.model_groups import partition_models


@dataclass(frozen=True, slots=True)
class GroupScore:
    model: tuple[str, str, str]
    sample_size: int
    features: dict[str, Feature]
    families: dict[str, float]
    coverage: float
    confidence: float
    observed_weight: float
    score: float | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class CardScore:
    external_card_id: str
    groups: tuple[GroupScore, ...]
    unknown_reviews: int
    score: float | None


def analyze_card(
    card: Card, variants: tuple[Variant, ...], revisions: tuple[ReviewRevision, ...],
    settings: Settings, *, exhausted: bool, min_reviews: int,
    embeddings: EmbeddingService | None = None, evidence=None,
) -> CardScore:
    if min_reviews < 1:
        raise ValueError("min_reviews must be positive")
    if len(revisions) > settings.collection.limits.max_reviews:
        raise ValueError("Review limit exceeded")
    if settings.semantic.enabled and embeddings is None:
        raise ValueError("Semantic analysis enabled but no embedding service supplied")
    groups, unknown = partition_models(card, variants, revisions)
    cfg = settings.scoring
    results = []
    attribution = (len(revisions) - unknown) / len(revisions) if revisions else 0.0
    if evidence is not None:
        evidence[-1, 'review_count'] = revisions
        assigned = {r.review_id for group in groups for r in group.revisions}
        evidence[-1, 'unknown_reviews'] = tuple(r for r in revisions if r.review_id not in assigned)
    for group_number, group in enumerate(groups):
        members = {} if evidence is not None else None
        features = extract_features(group.revisions, settings.analysis, exhausted=exhausted,
                                    burst_threshold=cfg.thresholds["burst_strength"].low, members=members)
        if settings.semantic.enabled and embeddings is not None:
            features.update(semantic_features(group.revisions, embeddings, members=members))
        if evidence is not None:
            evidence[group_number, 'review_count'] = group.revisions
            evidence.update({(group_number, key): rows for key, rows in members.items()})
        scaled = {}
        for key, feature in features.items():
            if feature.value is not None and key in cfg.thresholds:
                threshold = cfg.thresholds[key]
                scaled[key] = max(0.0, min(1.0, (feature.value - threshold.low)
                                           / (threshold.high - threshold.low)))
        families = {}
        for name, keys in {
            "text_similarity": ("exact_duplicate_ratio", "near_duplicate_ratio", "semantic_cluster_ratio"),
            "temporal": ("burst_strength", "burst_ratio"),
            "combined": ("duplicate_burst_ratio",),
            "text_form": ("short_review_ratio",), "rating": ("five_star_ratio",),
        }.items():
            available = [scaled[k] for k in keys if k in scaled]
            if available and cfg.weights[name] > 0:
                families[name] = max(available)
        # Author/media are descriptive until thresholds are explicitly configured.
        coverage = sum(cfg.weights[k] for k in families)
        size = len(group.revisions)
        # Weight actual field coverage, not just the presence of a single observation.
        denominators = {
            "text_similarity": max((features[k].denominator or 0 for k in (
                "exact_duplicate_ratio", "near_duplicate_ratio", "semantic_cluster_ratio",
            ) if k in scaled), default=0),
            "text_form": features["short_review_ratio"].denominator,
            "rating": features["five_star_ratio"].denominator,
            "temporal": size,
            "combined": features["duplicate_burst_ratio"].denominator,
        }
        observed_weight = sum(cfg.weights[k] * (denominators[k] or 0) / size
                              for k in families) if size else 0.0
        confidence = min(1.0, size / cfg.target_sample_size) * observed_weight * attribution
        # Combined is derived, not independent; rating alone cannot establish risk.
        independent = len(set(families) - {"combined"})
        reason = None
        if size < min_reviews:
            reason = "insufficient_reviews"
        elif coverage <= 0 or coverage < cfg.min_feature_coverage:
            reason = "insufficient_feature_coverage"
        elif independent < cfg.min_independent_feature_groups:
            reason = "insufficient_independent_features"
        elif confidence < cfg.min_confidence:
            reason = "insufficient_confidence"
        score = None if reason else 100 * sum(cfg.weights[k] * v for k, v in families.items()) / coverage
        results.append(GroupScore(group.key, size, features, families, coverage, confidence, observed_weight, score, reason))
    valid = [g.score for g in results if g.score is not None]
    return CardScore(card.identity.external_card_id, tuple(results), unknown, max(valid) if valid else None)
