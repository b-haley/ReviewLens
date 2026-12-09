"""Shared computation for normalized samples. No marketplace or GUI dependencies."""
import asyncio
from dataclasses import dataclass

from reviewlens.analysis.content_metrics import (
    ContentMetrics,
    analyze_content,
    analyze_model_content,
)
from reviewlens.analysis.observed_temporal import observed_temporal, scoring_settings
from reviewlens.scoring.statistical import CardScore, analyze_card


@dataclass(slots=True)
class ComputedSample:
    score: CardScore
    content: ContentMetrics
    evidence: dict
    decisions: dict
    temporal: tuple | None


async def analyze_sample(card, variants, revisions, settings, *, exhausted,
                         live, all_reviews, embeddings=None, absa=None,
                         chronological_complete=False, progress=lambda _: None):
    """Keep existing scoring/ABSA policy, including conservative DOM coverage."""
    evidence = {}
    decisions = {}
    effective = scoring_settings(settings, len(revisions), all_reviews) if live else settings
    kwargs = {
        "exhausted": exhausted,
        "min_reviews": settings.collection.limits.default_min_reviews,
        "embeddings": embeddings,
        "evidence": evidence,
    }
    if live:
        if absa is None:
            raise ValueError("Live content analysis requires an ABSA service")
        score = await asyncio.to_thread(analyze_card, card, variants, revisions, effective, **kwargs)
        content = await analyze_model_content(absa, revisions, progress=progress,
                                              evidence=evidence, decisions=decisions)
        temporal = await asyncio.to_thread(observed_temporal, card, variants, revisions, settings,
                                           requested=all_reviews, complete=chronological_complete,
                                           evidence=evidence)
    else:
        score = analyze_card(card, variants, revisions, effective, **kwargs)
        content = analyze_content(card.title, revisions, embeddings=embeddings, evidence=evidence)
        temporal = None
    return ComputedSample(score, content, evidence, decisions, temporal)
