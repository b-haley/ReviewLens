"""Metric labels and colors shared by the desktop and exported reports."""

FEATURE_NAMES = {
    "exact_duplicate_ratio": "Точные дубликаты",
    "near_duplicate_ratio": "Похожие тексты",
    "semantic_cluster_ratio": "Семантически похожие отзывы",
    "semantic_cluster_count": "Количество семантических кластеров",
    "short_review_ratio": "Короткие отзывы",
    "five_star_ratio": "Оценки 5★",
    "photo_ratio": "Отзывы с фото",
    "repeat_author_ratio": "Повторяющиеся авторы",
    "burst_strength": "Сила временного всплеска",
    "burst_ratio": "Отзывы во всплеске",
    "duplicate_burst_ratio": "Дубликаты во всплеске",
}

DESCRIPTIONS = {
    'exact_duplicate_ratio': 'Доля отзывов с полностью совпадающим текстом.',
    'near_duplicate_ratio': 'Доля отзывов, тексты которых очень похожи.',
    'semantic_cluster_ratio': 'Доля отзывов, объединённых по сходству смысла.',
    'semantic_cluster_count': 'Количество выявленных групп близких по смыслу текстов.',
    'short_review_ratio': 'Доля коротких отзывов по критериям алгоритма.',
    'five_star_ratio': 'Доля отзывов с максимальной оценкой — пять звёзд.',
    'photo_ratio': 'Доля отзывов, содержащих фотографии.',
    'repeat_author_ratio': 'Доля отзывов, связанных с повторяющимися авторами.',
    'burst_strength': 'Выраженность необычного всплеска активности во времени; не процент.',
    'burst_ratio': 'Доля отзывов, попавших в периоды всплеска активности.',
    'duplicate_burst_ratio': 'Показатель доли дубликатов во время всплеска активности.',
}
REASON_NAMES = {
    'insufficient_reviews': 'Слишком мало отзывов для устойчивой оценки.',
    'insufficient_feature_coverage': 'Недостаточно доступных признаков.',
    'insufficient_independent_features': 'Мало независимых групп признаков.',
    'insufficient_confidence': 'Недостаточная достоверность исходных данных.',
}
SOURCE_NAMES = {'synthetic': 'Демонстрационные данные', 'live': 'Реальные данные', 'browser': 'Браузер',
                'http': 'HTTP', 'dom': 'Видимые элементы страницы', 'html': 'Импорт HTML'}
STOP_NAMES = {
    "saved_snapshot": "Сохранённая выборка (без нового сбора)",
    'requested_limit': 'Достигнут заданный лимит отзывов',
    'http_401': 'Источник требует авторизации',
    'http_403': 'Источник ограничил доступ (HTTP 403)',
    'http_407': 'Требуется авторизация прокси',
    'http_429': 'Площадка ограничила частоту запросов (HTTP 429)',
    'http_451': 'Источник недоступен (HTTP 451)',
    'http_498': 'Источник ограничил доступ (HTTP 498)',
    'browser_error': 'Ошибка браузера; сохранена доступная выборка',
    'no_growth': 'Новые отзывы перестали появляться',
    'time_limit': 'Достигнут лимит времени',
    'iteration_limit': 'Достигнут лимит прокрутки',
    'html_size_limit': 'Достигнут безопасный размер страницы',
    'browser_closed': 'Браузер закрыт',
    'scope_changed': 'Область отзывов изменилась',
    'list_changed': 'Порядок отзывов изменился',
    'different_product': 'Открыт другой товар',
    'contract_unconfirmed': 'Не удалось подтвердить структуру отзывов',
    'access_denied_cached': 'Доступ ограничен; использована сохранённая выборка',
    'source_coverage_unknown': 'Полнота источника не подтверждена',
    'page_limit': 'Достигнут лимит страниц',
    'repeated_page': 'Источник повторил страницу',
    'repeated_cursor': 'Источник повторил указатель страницы',
    'AccessDenied': 'Источник ограничил доступ',
    'RateLimited': 'Площадка ограничила частоту запросов',
    'TemporaryFailure': 'Временная ошибка источника',
    'ContractError': 'Структура данных источника не подтверждена',
}

def theme_colors(dark: bool) -> tuple[str, str, str, str, str, str]:
    if dark:
        return '#111827', '#1f2937', '#f1f5f9', '#cbd5e1', '#475569', '#60a5fa'
    return '#f4f6fb', '#ffffff', '#172033', '#475569', '#cbd5e1', '#2563eb'
