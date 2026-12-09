"""Shared, presentation-only labels and colors; no Qt dependency."""

NEUTRAL = "#64748b"


def quality_color(value):
    if value is None:
        return NEUTRAL
    if value < 40:
        return "#DC2626"
    if value <= 80:
        return "#D97706"
    return "#16A34A"


def risk_color(value):
    return quality_color(None if value is None else 100 - value)


def metric_assessment(title, value, metric=None):
    """Qualitative labels are display guidance, not a calibrated fraud classifier."""
    if value is None:
        return 'Недостаточно данных', NEUTRAL
    if title in ('Индекс оригинальности', 'Оригинальность', 'Индекс оригинальности модели'):
        text = 'Высокая оригинальность' if value > 80 else ('Низкая оригинальность' if value < 40 else 'Средняя оригинальность')
        return text, quality_color(value)
    if title in ('Выраженность аномалий', 'Аномалии'):
        text = 'Низкая выраженность аномалий' if value < 20 else ('Высокая выраженность аномалий' if value > 60 else 'Умеренная выраженность аномалий')
        return text, risk_color(value)
    if title in ('Достаточность данных', 'Покрытие признаков'):
        text = 'Высокий показатель' if value > 80 else ('Низкий показатель' if value < 40 else 'Средний показатель')
        return text, quality_color(value)
    if metric and metric.endswith('_ratio') and value == 0:
        return 'Отсутствует', metric_assessment(title, 1, metric)[1]
    if metric == 'five_star_ratio':
        if value > 85:
            return 'Высокая доля положительных оценок', '#16A34A'
        if value >= 60:
            return 'Средняя доля положительных оценок', '#D97706'
        return 'Низкая доля положительных оценок', '#DC2626'
    if metric in ('size_mismatch_ratio', 'quality_issue_ratio'):
        return ('Мало жалоб' if value < 20 else ('Много жалоб' if value > 60 else 'Умеренная доля жалоб')), risk_color(value)
    if metric == 'quality_positive_ratio':
        return ('Много положительных упоминаний' if value > 80 else ('Мало упоминаний' if value < 40 else 'Умеренная доля упоминаний')), NEUTRAL
    if metric in ('exact_duplicate_ratio', 'near_duplicate_ratio', 'repeat_author_ratio', 'duplicate_burst_ratio', 'semantic_cluster_ratio', 'burst_ratio'):
        text = 'Малая доля' if value < 20 else ('Большая доля' if value > 60 else 'Умеренная доля')
        return text, risk_color(value)
    # Short texts, photos, stars and unknown ratios have no standalone polarity.
    text = 'Низкая доля' if value < 20 else ('Высокая доля' if value > 80 else 'Средняя доля')
    return text, NEUTRAL
