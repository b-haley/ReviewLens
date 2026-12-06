"""Conservative, explainable dashboard label; not a verified fraud verdict."""

from math import isfinite

SUSPICIOUS_COLOR = '#facc15'


def fraction(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if isfinite(value) and 0 <= value <= 1 else None


def assessment(card):
    score = getattr(card.result, 'score', None)
    risk = fraction(score / 100) if isinstance(score, (int, float)) and not isinstance(score, bool) else None
    empty = fraction(getattr(getattr(card, 'content_metrics', None), 'no_text_ratio', None))
    groups = tuple(g for g in getattr(card.result, 'groups', ()) if g.sample_size > 0)
    similarities = []
    group_coverage = []
    for group in groups:
        values = [fraction(getattr(group.features.get(key), 'value', None))
                  for key in ('exact_duplicate_ratio', 'near_duplicate_ratio', 'semantic_cluster_ratio')]
        known = [value for value in values if value is not None]
        similarities.extend(known)
        group_coverage.append(bool(known) and getattr(group, 'score', None) is not None)
    similarity = max(similarities, default=None)
    # Severe risk requires corroboration by textual repetition, never empty reviews alone.
    if risk is not None and risk > .6 and similarity is not None and similarity >= .35:
        return ('✕ Не прошел проверку', '#b91c1c', 'Высокая выраженность аномалий и существенная доля похожих или повторных отзывов.')
    if (risk is not None and risk < .2 and empty is not None and empty < .4
            and similarity is not None and similarity < .2 and groups and all(group_coverage)
            and not getattr(card.result, 'unknown_reviews', 0)):
        return ('✓ Высокая оригинальность', '#15803d', 'Мало выявленных аномалий и повторов, доля отзывов без текста ниже 40%.')
    return ('! Подозрительно', SUSPICIOUS_COLOR, 'Есть признаки риска или недостаточно данных для положительной оценки. Это не доказательство накрутки.')
