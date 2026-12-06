"""Marketplace selection and read-only visual analysis widgets."""

import re
from math import isfinite
from urllib.parse import urlsplit

from PySide6.QtCore import QRectF, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from reviewlens.domain.enums import Marketplace
from reviewlens.presentation import DESCRIPTIONS, REASON_NAMES, theme_colors
from reviewlens.ui.content_metrics import ABSA_METRICS, aspect_counts
from reviewlens.ui.feedback_dialog import FeedbackDialog
from reviewlens.ui.product_header import product_header
from reviewlens.ui.review_dialog import show_metric_reviews

MARKETS = (Marketplace.WB,)
NAMES = {Marketplace.WB: "WB"}
BRANDS = {Marketplace.WB: "#A72BC5"}
NEUTRAL = "#64748b"
BLUE = "#2563eb"


def classify_input(value: str) -> tuple[str, Marketplace | None]:
    value = value.strip()
    if not value:
        return "empty", None
    if "://" in value or value.startswith(("//", "www.")):
        try:
            url = urlsplit(value)
            host = url.hostname
            if url.scheme != "https" or url.username or url.password or url.port is not None:
                return "invalid_url", None
        except ValueError:
            return "invalid_url", None
        if host in ("wildberries.ru", "www.wildberries.ru"):
            return "url", Marketplace.WB
        return "invalid_url", None
    if value.isascii() and value.isdecimal():
        return "sku", Marketplace.WB
    return "query", Marketplace.WB


class MarketplacePicker(QWidget):
    """Single marketplace indicator; valid input selects WB automatically."""

    currentIndexChanged = Signal(int)
    selectionChanged = Signal()

    def __init__(self, parent=None, *, allow_query=True):
        super().__init__(parent)
        self.allow_query = allow_query
        self.kind = "empty"
        self._selected = ()
        self._value = ""
        self.buttons = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for market in MARKETS:
            button = QPushButton(NAMES[market])
            button.setCheckable(True)
            button.setMinimumHeight(36)
            button.setMinimumWidth(94)
            button.setAccessibleName(NAMES[market])
            color = BRANDS[market]
            button.setStyleSheet(
                f"QPushButton {{color: {color}; background: transparent; border: 2px solid {color};"
                "border-radius: 9px; padding: 5px 15px; font-family: 'Segoe UI';"
                "font-size: 15px; font-weight: 800;}"
                f"QPushButton:checked {{background: {color}; color: white;}}"
                "QPushButton:disabled:!checked {color: #94a3b8; border-color: #94a3b8;}"
                f"QPushButton:disabled:checked {{background: {color}; color: white;}}"
                "QPushButton:focus {border: 3px solid #64748b;}"
            )
            button.clicked.connect(lambda checked, m=market: self._clicked(m, checked))
            self.buttons[market] = button
            layout.addWidget(button)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint, 1)
        self._render()

    def selected_markets(self) -> tuple[Marketplace, ...]:
        return self._selected

    def currentData(self):
        return self._selected[0].value if self._selected else None

    def currentIndex(self):
        return MARKETS.index(self._selected[0]) if self._selected else -1

    def setCurrentIndex(self, index):
        if self.kind in ("sku", "query"):
            self._set((MARKETS[index],) if 0 <= index < len(MARKETS) else ())

    def set_input(self, value: str) -> None:
        value = value.strip()
        if value == self._value:
            return
        self._value = value
        self.kind, detected = classify_input(value)
        if self.kind == "query" and not self.allow_query:
            self.kind = "unsupported_query"
            detected = None
        self._set((detected,) if detected is not None else ())

    def _clicked(self, market: Marketplace, checked: bool) -> None:
        if self.kind == "sku":
            self._set((market,) if checked else ())
        elif self.kind == "query":
            self._set(tuple(m for m in MARKETS if (checked if m == market else m in self._selected)))
        else:
            self._render()

    def _set(self, selected: tuple[Marketplace, ...]) -> None:
        self._selected = selected
        self._render()
        self.currentIndexChanged.emit(self.currentIndex())
        self.selectionChanged.emit()

    def _render(self) -> None:
        for market, button in self.buttons.items():
            button.setChecked(market in self._selected)
            button.setEnabled(False)
        hints = {
            "empty": "Сначала введите артикул или ссылку",
            "unsupported_query": "Введите ссылку или числовой артикул",
            "sku": "",
            "query": "",
            "url": "",
            "invalid_url": "Нужна прямая HTTPS-ссылка Wildberries",
        }
        self.hint.setText(hints[self.kind])

    def selection_error(self) -> str:
        if self.kind == "empty":
            return "Введите ссылку, артикул или запрос" if self.allow_query else "Введите ссылку или артикул"
        if self.kind == "unsupported_query":
            return "Поиск по названию отключён. Введите ссылку или артикул."
        if self.kind == "invalid_url":
            return "Поддерживаются прямые HTTPS-ссылки Wildberries"
        if not self._selected:
            return "Введите ссылку или артикул Wildberries"
        if self.kind == "sku" and len(self._selected) != 1:
            return "Введите артикул Wildberries"
        return ""


def percentage(value, scale=1.0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value) * scale
    return result if isfinite(result) and 0 <= result <= 100 else None


def originality(score):
    """Display-only inverse of anomaly score, not a probability."""
    value = percentage(score)
    return None if value is None else 100.0 - value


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


def percent_text(value):
    return "н/д" if value is None else f"{value:.1f}%"


class Ring(QWidget):
    def __init__(self, value, color, parent=None):
        super().__init__(parent)
        self.value, self.color = value, color
        self.setMinimumSize(86, 86)
        self.setMaximumSize(112, 112)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(percent_text(value))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width(), self.height()) - 14
        rect = QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(rect)
        if self.value is not None and self.value > 0:
            painter.setPen(QPen(QColor(self.color), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(rect, 90 * 16, -round(self.value * 360 * 16 / 100))
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(14)
        painter.setFont(font)
        foreground = QColor(self.color)
        if self.palette().color(QPalette.ColorRole.Window).lightness() < 128:
            foreground = foreground.lighter(145)
        painter.setPen(foreground)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, percent_text(self.value))
        painter.end()


def progress_bar(value, color, parent=None):
    bar = QProgressBar(parent)
    bar.setRange(0, 1000)
    bar.setValue(round(value * 10) if value is not None else 0)
    bar.setFormat(percent_text(value))
    bar.setAccessibleName(percent_text(value))
    bar.setMinimumHeight(22)
    bar.setStyleSheet(
        "QProgressBar {border: 1px solid #94a3b8; border-radius: 6px;"
        "text-align: center; font-weight: 600;}"
        f"QProgressBar::chunk {{background: {color}; border-radius: 5px;}}"
    )
    return bar


def label(text, bold=False):
    widget = QLabel(clean_text(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    if bold:
        widget.setStyleSheet("font-weight: 700;")
    return widget


def metric_tile(title, value, color):
    tile = QFrame()
    tile.setFrameShape(QFrame.Shape.StyledPanel)
    layout = QVBoxLayout(tile)
    layout.setContentsMargins(5, 5, 5, 5)
    layout.addWidget(label(title, True), alignment=Qt.AlignmentFlag.AlignHCenter)
    layout.addWidget(Ring(value, color), alignment=Qt.AlignmentFlag.AlignHCenter)
    return tile


# Dashboard and presentation helpers.
MOJIBAKE = re.compile(r'(?:[РС][^\s]){3,}')
MOJIBAKE_WORD = re.compile(r'(?:[РС][^\s]){2,}')
BROKEN_ASCII = re.compile(r'(?:P[|°µ±»><]|C[†+‰]|PIC|Cfo)')


def repair_text(text):
    """Repair only reversible, recognizable UTF-8 misdecoding."""
    def decode(match):
        fragment = match.group()
        for codec in ('cp1251', 'latin1', 'cp1252'):
            try:
                candidate = fragment.encode(codec).decode('utf-8')
            except UnicodeError:
                continue
            if re.search(r'[А-Яа-яЁё]', candidate) and not MOJIBAKE.search(candidate):
                return candidate
        return fragment
    # First try the full message, which preserves short words and punctuation.
    if MOJIBAKE.search(text) or len(re.findall(r'[ÐÑ][^\s]', text)) >= 3:
        for codec in ('cp1251', 'latin1', 'cp1252'):
            try:
                candidate = text.encode(codec).decode('utf-8')
            except UnicodeError:
                continue
            if re.search(r'[А-Яа-яЁё]', candidate):
                return candidate
    return MOJIBAKE_WORD.sub(decode, text) if MOJIBAKE.search(text) else text


def clean_text(value):
    """Repair reversible misdecoding; never invent missing diagnostics."""
    text = repair_text('' if value is None else str(value))
    if len(BROKEN_ASCII.findall(text)) >= 4 or MOJIBAKE.search(text) or '\ufffd' in text or len(re.findall(r'[ÐÑ][^\s]', text)) >= 3:
        prefix = re.split(r'\s*[—–]\s*', text, maxsplit=1)[0].strip()
        if prefix not in ('Частично', 'Ошибка', 'Готово', 'Завершено', 'Выполняется'):
            prefix = ''
        return (prefix + ' — ' if prefix else '') + 'Сообщение повреждено. Проверьте журнал сбора.'
    return text


class StatusLabel(QLabel):
    def __init__(self, value='', parent=None):
        super().__init__(clean_text(value), parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def setText(self, value):
        super().setText(clean_text(value))


def apply_theme(dark):
    app = QApplication.instance()
    if app is None:
        return
    bg, panel, text, muted, border, accent = theme_colors(dark)
    app.setStyle('Fusion')
    palette = QPalette()
    for role, color in ((QPalette.ColorRole.Window, bg), (QPalette.ColorRole.Base, panel),
                        (QPalette.ColorRole.AlternateBase, bg), (QPalette.ColorRole.WindowText, text),
                        (QPalette.ColorRole.Text, text), (QPalette.ColorRole.Button, panel),
                        (QPalette.ColorRole.ButtonText, text), (QPalette.ColorRole.Mid, border),
                        (QPalette.ColorRole.Highlight, accent), (QPalette.ColorRole.HighlightedText, '#ffffff' if not dark else '#111827'),
                        (QPalette.ColorRole.ToolTipBase, panel), (QPalette.ColorRole.ToolTipText, text)):
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor('#8793a4'))
    app.setPalette(palette)
    app.setStyleSheet(f'''
        QWidget {{ font-family: "Segoe UI"; font-size: 13px; }}
        QMainWindow, QDialog {{ background: {bg}; }}
        QLabel {{ color: {text}; }}
        QLabel[role="description"] {{ color: {muted}; font-size: 12px; }}
        QFrame[role="metric"], QWidget#sessionSidebar {{ background: {panel}; border: 1px solid {border}; border-radius: 10px; }}
        QLineEdit, QComboBox, QSpinBox, QListWidget, QTableWidget, QPlainTextEdit {{ background: {panel}; color: {text}; border: 1px solid {border}; border-radius: 6px; padding: 5px; }}
        QHeaderView::section {{ background: {panel}; color: {text}; padding: 7px; border: 0; border-bottom: 1px solid {border}; }}
        QPushButton, QToolButton {{ background: {panel}; color: {text}; border: 1px solid {border}; border-radius: 7px; padding: 7px 10px; }}
        QPushButton:hover, QToolButton:hover {{ border-color: {accent}; }}
        QPushButton:disabled {{ color: #8793a4; }}
        QPushButton:checked {{ border: 2px solid {accent}; }}
        QCheckBox#allReviewsCheck, QCheckBox#showBrowserCheck {{ color: {text}; spacing: 8px; }}
        QCheckBox#allReviewsCheck::indicator, QCheckBox#showBrowserCheck::indicator {{ width: 18px; height: 18px; border: 2px solid {text}; border-radius: 4px; background: {panel}; }}
        QCheckBox#allReviewsCheck::indicator:checked, QCheckBox#showBrowserCheck::indicator:checked {{ border: 2px solid #2563eb; background: #2563eb; }}
        QCheckBox#allReviewsCheck::indicator:hover, QCheckBox#showBrowserCheck::indicator:hover {{ border-color: {accent}; }}
        QCheckBox#allReviewsCheck:focus, QCheckBox#showBrowserCheck:focus {{ color: {accent}; }}
        QToolButton#limitArrow {{ padding: 0px; border-radius: 4px; }}
        QSplitter::handle {{ background: {border}; }}
        QScrollArea {{ border: 0; background: {bg}; }}
        QProgressBar {{ color: {text}; background: {panel}; border: 1px solid {border}; border-radius: 5px; text-align: center; }}
        QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
    ''')


def theme_switch(parent):
    settings = QSettings('ReviewLens', 'Desktop')
    button = QPushButton(parent)
    button.setCheckable(True)
    button.setChecked(settings.value('appearance/dark', False, type=bool))

    def changed(dark):
        apply_theme(dark)
        button.setText('☀ Светлая тема' if dark else '☾ Тёмная тема')
        button.setAccessibleName('Переключить тему оформления')
        settings.setValue('appearance/dark', dark)

    button.toggled.connect(changed)
    changed(button.isChecked())
    return button


def description(text):
    widget = label(text)
    widget.setProperty('role', 'description')
    return widget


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


def ratio_counts(value, denominator):
    if value is None or not isinstance(denominator, int) or denominator <= 0:
        return None
    numerator = round(value * denominator)
    if not 0 <= numerator <= denominator or abs(value - numerator / denominator) > 1e-8:
        return None
    return numerator, denominator


def missing_features_text(group, names):
    missing = [names.get(key, key) for key, feature in group.features.items() if feature.value is None]
    return 'Недоступные признаки: ' + (', '.join(missing) if missing else 'нет') + '. Покрытие учитывает веса доступных групп признаков.'


def missing_data_text(group, card):
    parts = []
    target = getattr(card, 'target_sample_size', None)
    if target is not None and group.sample_size < target:
        parts.append(f'До целевой выборки не хватает {target - group.sample_size} отзывов')
    for key, name in (('short_review_ratio', 'тексты'), ('five_star_ratio', 'оценки'), ('photo_ratio', 'сведения о фото'), ('repeat_author_ratio', 'идентификаторы авторов')):
        feature = group.features.get(key)
        denominator = getattr(feature, 'denominator', None)
        if isinstance(denominator, int) and denominator < group.sample_size:
            parts.append(f'{name}: нет у {group.sample_size - denominator} отзывов')
        elif feature is None or feature.value is None:
            parts.append(f'{name}: нет достоверных данных')
    if getattr(card.result, 'unknown_reviews', 0):
        parts.append(f'не определена модель у {card.result.unknown_reviews} отзывов карточки')
    return 'Недостающие данные: ' + ('; '.join(parts) if parts else 'явных пробелов не обнаружено') + '.'


def tile(title, value, explanation, *, color=BLUE, kind='number', metric=None, counts=None, reviews=None,
         marketplace=None, feedback_ids=(), submitted_ids=None, on_feedback=None):
    frame = QFrame()
    frame.setProperty('role', 'metric')
    frame.setProperty('missingMetric', value is None or (kind == 'bar' and value == 0))
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(10, 9, 10, 9)
    layout.setSpacing(5)
    header = QHBoxLayout()
    header.addWidget(label(title, True), 1)
    if metric is not None and metric != 'no_text_ratio' and kind != 'ring':
        button = QPushButton('Просмотр отзывов')
        button.setObjectName('metricReviews')
        button.setStyleSheet('font-size: 11px; padding: 5px 6px;')
        button.setEnabled(bool(reviews) and value is not None and value not in (0, '0', '0.0') and (counts is None or counts[0] > 0))
        if reviews is None:
            button.setToolTip('Нет точного списка для этого показателя; сводные индексы не являются долей отзывов.')
        else:
            button.setToolTip(f'Отзывов в списке: {len(reviews)}')
            button.clicked.connect(lambda: show_metric_reviews(
                frame, title, reviews, marketplace, feedback_ids=feedback_ids, submitted_ids=submitted_ids,
                on_feedback=on_feedback,
            ))
        header.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
    layout.addLayout(header)
    if kind == 'ring':
        layout.addWidget(Ring(value, color if value is not None else NEUTRAL), alignment=Qt.AlignmentFlag.AlignHCenter)
    elif kind == 'bar':
        layout.addWidget(label(percent_text(value) + (f' ({counts[0]}/{counts[1]})' if counts is not None else ''), True))
        bar = progress_bar(value, metric_assessment(title, value, metric)[1])
        bar.setTextVisible(False)
        bar.setMinimumHeight(12)
        bar.setMaximumHeight(12)
        layout.addWidget(bar)
    else:
        value_label = label('н/д' if value is None else str(value), True)
        value_label.setStyleSheet('font-size: 19px; font-weight: 700;')
        layout.addWidget(value_label)
    if kind in ('ring', 'bar'):
        rating, rating_color = metric_assessment(title, value, metric)
        rating_label = label(rating, True)
        foreground = QColor(rating_color)
        if frame.palette().color(QPalette.ColorRole.Window).lightness() < 128:
            foreground = foreground.lighter(145)
        rating_label.setStyleSheet(f'color: {foreground.name()}; font-weight: 600;')
        layout.addWidget(rating_label)
    layout.addWidget(description(explanation))
    layout.addStretch()
    return frame


def add_tiles(layout, tiles, columns=3):
    grid = QGridLayout()
    grid.setSpacing(8)
    for i, widget in enumerate(tiles):
        grid.addWidget(widget, i // columns, i % columns)
    for i in range(columns):
        grid.setColumnStretch(i, 1)
    layout.addLayout(grid)


def number_text(value):
    if isinstance(value, bool):
        return 'Да' if value else 'Нет'
    if isinstance(value, (int, float)) and isfinite(value):
        return f'{value:g}' if isinstance(value, int) else f'{value:.2f}'
    return None


def duration_text(value):
    if value is None or not isfinite(value) or value < 0:
        return 'н/д'
    if value < 60:
        return f'{value:.1f} с'
    whole = int(value)
    hours, seconds = divmod(whole, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f'{hours} ч {minutes:02d} мин {seconds:02d} с' if hours else f'{minutes} мин {seconds:02d} с'


class StatisticsPanel(QScrollArea):
    """Central read-only dashboard. Unknown and unbounded values stay unscaled."""

    def __init__(self, feature_names, parent=None, extra_fields=(), *, feedback_root=None, submitted_ids=None):
        super().__init__(parent)
        self.feature_names = feature_names
        self.extra_fields = extra_fields
        self.feedback_root = feedback_root
        self.submitted_ids = submitted_ids if submitted_ids is not None else set()
        self.setWidgetResizable(True)
        self.clear_card()

    def _body(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        self.setWidget(body)
        body.show()
        return layout

    def show_message(self, message):
        layout = self._body()
        layout.addWidget(label('Статистика отзывов', True))
        layout.addWidget(description(clean_text(message)))
        layout.addStretch()

    def clear_card(self):
        self.show_message('Выберите задачу и карточку товара для просмотра статистики.')

    def show_card(self, card, result=None):
        layout = self._body()
        unavailable = []
        context = 'Карточка'
        scope = -1
        evidence = getattr(card, 'review_evidence', None) or {}
        market = getattr(result, 'marketplace', None)
        decisions = getattr(card, 'review_model_decisions', None) or {}
        product_sku = getattr(card, 'product_sku', None)
        version = getattr(getattr(card, 'content_metrics', None), 'model_version', None)

        def make_tile(title, value, explanation, *, metric=None, **kwargs):
            reviews = evidence.get((scope, metric)) if metric else None
            counts = kwargs.get('counts')
            if reviews is not None and counts is not None and len(reviews) != counts[0]:
                reviews = None  # Fail closed if older or incompatible evidence disagrees.
            feedback = None
            if self.feedback_root is not None and product_sku and version and scope == -1 and metric in ABSA_METRICS:
                def feedback(parent, review, review_number):
                    dialog = FeedbackDialog(parent, self.feedback_root, review, product_sku, version, metric,
                                            decisions[review.id], review_number=review_number)
                    return dialog.exec() == dialog.DialogCode.Accepted
            return tile(title, value, explanation, metric=metric, reviews=reviews, marketplace=market,
                        feedback_ids=decisions.keys(), submitted_ids=self.submitted_ids, on_feedback=feedback, **kwargs)

        def add_available(target, tiles, columns=3):
            available = []
            for widget in tiles:
                if widget.property('missingMetric'):
                    unavailable.append((context, widget))
                else:
                    available.append(widget)
            if available:
                add_tiles(target, available, columns)
        layout.addWidget(label('Статистика отзывов', True))
        layout.addWidget(product_header(card, getattr(result, 'marketplace', None)))
        layout.addWidget(label("Основные показатели", True))
        index = originality(card.result.score)
        risk = percentage(card.result.score)
        add_available(layout, [
            make_tile('Индекс оригинальности', index, 'Высокое значение означает меньше выявленных аномалий, но не гарантирует подлинность.', color=quality_color(index), kind='ring'),
            make_tile('Выраженность аномалий', risk, 'Максимальная оценка аномалий среди моделей. Высокое значение означает больше подозрительных паттернов, а не доказанную накрутку.', color=risk_color(risk), kind='ring'),
        ], 2)
        add_available(layout, [
            make_tile('Отзывов', number_text(card.reviews), 'Количество отзывов в анализируемой выборке.', metric='review_count'),
        ])
        for group_number, group in enumerate(card.result.groups):
            scope = group_number
            model = ' / '.join(clean_text(part) for part in group.model if part) or 'Без названия'
            context = 'Модель: ' + model
            layout.addWidget(label(context, True))
            group_index = originality(group.score)
            if len(card.result.groups) > 1:
                add_available(layout, [
                    make_tile('Индекс оригинальности модели', group_index, 'Обратная оценка аномалий для этой модели.', color=quality_color(group_index), kind='ring'),
                ])
            if getattr(group, 'reason', None):
                layout.addWidget(make_tile('Ограничение оценки', REASON_NAMES.get(group.reason, clean_text(group.reason)), 'Почему оценка может быть недоступна или ограничена.'))
            features = []
            observations = getattr(card, 'temporal_observations', None)
            observed = observations[group_number] if observations is not None and group_number < len(observations) else {}
            for key, feature in group.features.items():
                if key in (
                    "semantic_cluster_count", "near_duplicate_ratio",
                    "burst_ratio", "duplicate_burst_ratio", "repeat_author_ratio",
                ):
                    continue
                is_observed = key in observed and observed[key].value is not None
                if is_observed:
                    feature = observed[key]
                title = self.feature_names.get(key, clean_text(key))
                explanation = DESCRIPTIONS.get(key, 'Дополнительный показатель алгоритма; сам по себе не доказывает накрутку.')
                if key in ('burst_strength', 'burst_ratio', 'duplicate_burst_ratio') and not getattr(card, 'all_reviews', False):
                    continue
                if is_observed:
                    title += ' (выборка)'
                    explanation += ' Наблюдение по доступным датированным отзывам, без подтверждения полного охвата; в индекс не входит.'
                if key == 'short_review_ratio':
                    threshold = getattr(card, 'short_text_max_tokens', None)
                    explanation = (f'Короткий отзыв: не более {threshold} слов после обработки текста. Пустые тексты не учитываются в этой доле.' if threshold is not None else explanation)
                if key.endswith('_ratio'):
                    numerator = getattr(feature, 'numerator', None)
                    denominator = getattr(feature, 'denominator', None)
                    counts = (numerator, denominator) if feature.value is not None and isinstance(numerator, int) and isinstance(denominator, int) and denominator > 0 else None
                    if key in ('burst_ratio', 'duplicate_burst_ratio') and feature.value is None:
                        explanation += ' Требуются даты и подтверждённый охват периода.'
                    features.append(make_tile(title, percentage(feature.value, 100), explanation, kind='bar', metric=key, counts=counts))
                else:
                    features.append(make_tile(title, number_text(feature.value), explanation))
            add_available(layout, features, 2)
        scope = -1
        context = 'Содержание отзывов'
        content = getattr(card, 'content_metrics', None)
        text_count = content.with_text if content is not None else 0
        total_count = content.total if content is not None else 0
        layout.addWidget(label('Содержание отзывов', True))
        content_tiles = [
            make_tile('Отзывы без текста', percentage(content.no_text_ratio, 100) if content else None,
                 f'Доля пустых или состоящих из пробелов текстов среди всех {total_count} отзывов.', kind='bar', metric='no_text_ratio', counts=ratio_counts(content.no_text_ratio, total_count) if content else None),
        ]
        if content and content.method == 'absa':
            for key, (title, _, _) in ABSA_METRICS.items():
                numerator, denominator = aspect_counts(content.head_counts, key)
                value = percentage(numerator / denominator, 100) if denominator else None
                content_tiles.append(make_tile(
                    title, value,
                    f'Модель дала определённую оценку по этому аспекту для {denominator} из {text_count} текстовых отзывов.',
                    kind='bar', metric=key, counts=(numerator, denominator) if denominator else None,
                ))
            method = f'Модель {content.model_version}. Доли рассчитаны среди определённых ответов по каждому аспекту.'
            if content.truncated:
                method += f' Слишком длинные тексты исключены из оценок модели ({content.truncated}).'
        elif content and content.method == 'absa_unavailable':
            version = f' {content.model_version}' if content.model_version else ''
            method = f'Модель{version} недоступна. {content.model_message}'
        elif content and content.method == 'no_text':
            method = 'В выборке нет текстов для анализа моделью.'
        else:
            content_tiles.extend([
                make_tile('Несоответствие размеру', percentage(content.size_mismatch_ratio, 100) if content else None,
                 f'Доля отзывов о маломерности, большемерности или несоответствии размера среди {text_count} текстовых отзывов. Только для распознанной одежды и обуви.', kind='bar', metric='size_mismatch_ratio', counts=ratio_counts(content.size_mismatch_ratio, text_count) if content else None),
                make_tile('Жалобы на качество', percentage(content.quality_issue_ratio, 100) if content else None,
                 f'Доля из {text_count} текстовых отзывов с явными жалобами на брак, дефекты, материал или работу товара.', kind='bar', metric='quality_issue_ratio', counts=ratio_counts(content.quality_issue_ratio, text_count) if content else None),
                make_tile('Положительные отзывы о качестве', percentage(content.quality_positive_ratio, 100) if content else None,
                 f'Доля из {text_count} текстовых отзывов с явной похвалой качества. Один отзыв может содержать и жалобу, и похвалу.', kind='bar', metric='quality_positive_ratio', counts=ratio_counts(content.quality_positive_ratio, text_count) if content else None),
            ])
            method = ('Базовый метод: фразовые правила и локальная модель сходства.'
                      if content and content.method == 'rules_and_embeddings'
                      else 'Базовый метод: фразовые правила.')
        add_available(layout, content_tiles, 2)
        layout.addWidget(description(method))
        context = 'Время работы задачи'
        dated = getattr(card, 'dated_reviews', None)
        if dated is not None and getattr(card, 'all_reviews', False):
            layout.addWidget(description(f'Даты отзывов получены: {dated}/{card.reviews}. Временные показатели требуют достаточного периода наблюдения.'))
        if getattr(card, 'stop_reason', None) == 'configured_limit':
            layout.addWidget(description('Достигнут защитный предел DOM-сбора.'))
        if not getattr(card, 'exhausted', False) and getattr(card, 'all_reviews', False):
            layout.addWidget(description('Полный охват не подтверждён; проанализирована полученная выборка.'))
        if result is not None:
            time_tile = QFrame()
            time_tile.setProperty('role', 'metric')
            time_layout = QVBoxLayout(time_tile)
            time_layout.addWidget(label('Время работы задачи', True))
            total = label(duration_text(result.elapsed_seconds), True)
            total.setStyleSheet('font-size: 23px; font-weight: 700;')
            time_layout.addWidget(total)
            if result.collection_seconds is not None:
                time_layout.addWidget(description('Получение отзывов: ' + duration_text(result.collection_seconds)))
            else:
                unavailable.append((context, make_tile('Получение отзывов', None, 'Время получения отзывов не измерено.')))
            if result.analysis_seconds is not None:
                time_layout.addWidget(description('Анализ: ' + duration_text(result.analysis_seconds)))
            else:
                unavailable.append((context, make_tile('Время анализа', None, 'Время анализа не измерено.')))
            time_layout.addWidget(description('Общее время от запуска задачи до результата; включает служебные операции, но не ожидание в очереди и предварительный поиск.'))
            if result.elapsed_seconds is None:
                unavailable.append((context, time_tile))
            else:
                layout.addWidget(time_tile)
        if unavailable:
            missing_title = f'Метрики без соответствующих отзывов ({len(unavailable)})'
            missing_toggle = QPushButton('▸ ' + missing_title)
            missing_toggle.setCheckable(True)
            missing = QWidget()
            missing_layout = QVBoxLayout(missing)
            missing_layout.setContentsMargins(0, 0, 0, 0)
            last_context = None
            pending = []
            for group_name, widget in unavailable:
                if group_name != last_context:
                    if pending:
                        add_tiles(missing_layout, pending, 2)
                        pending = []
                    missing_layout.addWidget(label(group_name, True))
                    last_context = group_name
                pending.append(widget)
            if pending:
                add_tiles(missing_layout, pending, 2)
            missing.hide()
            missing_toggle.toggled.connect(missing.setVisible)
            missing_toggle.toggled.connect(lambda checked: missing_toggle.setText(('▾ ' if checked else '▸ ') + missing_title))
            layout.addWidget(missing_toggle)
            layout.addWidget(missing)
        layout.addStretch()
