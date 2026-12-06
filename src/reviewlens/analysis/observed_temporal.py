"""Read-only temporal observations for incomplete full-collection attempts."""

from reviewlens.analysis.statistical import extract_features
from reviewlens.grouping.model_groups import partition_models

TEMPORAL_KEYS = ('burst_strength', 'burst_ratio', 'duplicate_burst_ratio')


def observed_temporal(card, variants, revisions, settings, *, requested, complete, evidence=None):
    if not requested or complete:
        return None
    groups, _ = partition_models(card, variants, revisions)
    results = []
    for group_number, group in enumerate(groups):
        members = {} if evidence is not None else None
        dated = tuple(r for r in group.revisions if r.published_at is not None)
        features = extract_features(dated, settings.analysis, exhausted=True,
                                    burst_threshold=settings.scoring.thresholds['burst_strength'].low, members=members)
        results.append({key: features[key] for key in TEMPORAL_KEYS})
        if evidence is not None:
            for key in TEMPORAL_KEYS:
                if key in members and features[key].value is not None:
                    evidence[group_number, key] = members[key]
    return tuple(results)


def scoring_settings(settings, count, requested):
    # Full mode is bounded by the collector's existing time/page/size guards,
    # not by the user's numeric review field. Only extend the scoring input bound.
    if not requested or count <= settings.collection.limits.max_reviews:
        return settings
    limits = settings.collection.limits.model_copy(update={'max_reviews': count})
    collection = settings.collection.model_copy(update={'limits': limits})
    return settings.model_copy(update={'collection': collection})
