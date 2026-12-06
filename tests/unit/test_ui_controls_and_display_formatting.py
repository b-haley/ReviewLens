from datetime import UTC, datetime

from reviewlens.marketplaces.live.observations import safe_image, visible_day
from reviewlens.ui.controls import next_limit
from reviewlens.ui.visuals import metric_assessment, ratio_counts


def test_limit_steps():
    assert next_limit(1, 1, 1, 1000) == 2
    assert next_limit(200, 1, 1, 1000) == 220
    assert next_limit(200, -1, 1, 1000) == 180
    assert next_limit(1, -1, 1, 1000) == 1
    assert next_limit(1000, 1, 1, 1000) == 1000


def test_percent_counts_and_stars():
    assert ratio_counts(.36, 100) == (36, 100)
    assert ratio_counts(.5, None) is None
    assert metric_assessment('Оценки', 86, 'five_star_ratio')[1] == '#16A34A'
    assert metric_assessment('Оценки', 85, 'five_star_ratio')[1] == '#D97706'
    assert metric_assessment('Оценки', 59, 'five_star_ratio')[1] == '#DC2626'


def test_dates_and_image_hosts():
    observed = datetime(2026, 12, 1, 12, tzinfo=UTC)
    assert visible_day('вчера', observed).day == 30
    assert visible_day('15 ноября 2026', observed).month == 11
    assert visible_day('неизвестно', observed) is None
    assert safe_image('https://basket-01.wbbasket.ru/image.jpg') is not None
    assert safe_image('https://wbbasket.ru.example.com/image.jpg') is None
