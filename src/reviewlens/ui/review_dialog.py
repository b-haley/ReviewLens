"""One scrollable page of the exact metric evidence, without empty review cards."""

from collections import Counter
from html import escape

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QTextDocument
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QTextBrowser, QVBoxLayout

_FEEDBACK_CAPTION = 'Не соответствует разделу'
_PILL_IMAGE = 'review-action-pill.png'
_DISABLED_PILL_IMAGE = 'review-action-disabled.png'


def marketplace_accent(marketplace):
    return '#a21caf' if getattr(marketplace, 'value', marketplace) == 'wb' else '#64748b'


def _action_pill(browser, accent, name):
    """Draw a rounded button resource for the Qt rich-text review list."""
    font = browser.font()
    font.setBold(True)
    metrics = QFontMetrics(font)
    width = metrics.horizontalAdvance(_FEEDBACK_CAPTION) + 22
    height = max(28, metrics.height() + 10)
    image = QImage(width * 2, height * 2, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(accent))
    bounds = QRectF(0, 0, width, height)
    painter.drawRoundedRect(bounds, height / 2, height / 2)
    painter.setFont(font)
    painter.setPen(QColor('white'))
    painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, _FEEDBACK_CAPTION)
    painter.end()
    browser.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), image)
    return f'width="{width}" height="{height}"'


def review_text(review):
    original = getattr(review, 'text_original', None) or ''
    normalized = getattr(review, 'text_normalized', None) or ''
    return original.strip() or normalized.strip()


def summarize_reviews(reviews):
    counts = Counter()
    blank = 0
    rows = []
    for review in reviews:
        rating = getattr(review, 'rating', None)
        if isinstance(rating, int) and not isinstance(rating, bool) and 1 <= rating <= 5:
            counts[rating] += 1
        else:
            counts[None] += 1
        text = review_text(review)
        if text:
            rows.append((review, text))
        else:
            blank += 1
    return blank, counts, rows


def review_html(rows, accent, foreground, background, muted, *, feedback_rows=(), submitted_rows=(),
                start_index=1, pill_dimensions=''):
    parts = []
    for index, (review, text) in enumerate(rows, start_index):
        rating = getattr(review, 'rating', None)
        stars = ('★' * rating + '☆' * (5 - rating)) if isinstance(rating, int) and not isinstance(rating, bool) and 1 <= rating <= 5 else 'Оценка неизвестна'
        published = getattr(review, 'published_at', None)
        date = published.strftime('%d.%m.%Y') if published is not None else 'Дата неизвестна'
        photo = getattr(review, 'has_photo', None)
        photo_text = 'С фото' if photo is True else 'Без фото' if photo is False else 'Фото: нет данных'
        safe_text = escape(text).replace('\n', '<br/>')
        action = (
            f'<td align="right" valign="top"><img src="{_DISABLED_PILL_IMAGE}" '
            f'alt="Исправление отправлено" {pill_dimensions}/></td>'
            if index in submitted_rows else
            (
            f'<td align="right" valign="top"><a href="review-feedback:{index}" title="{_FEEDBACK_CAPTION}">'
            f'<img src="{_PILL_IMAGE}" alt="{_FEEDBACK_CAPTION}" {pill_dimensions}/></a></td>'
            if index in feedback_rows else ''
            )
        )
        header = (f'<span style="color:{accent}; font-weight:bold">{escape(stars)}</span> '
                  f'<span style="color:{muted}"> · {escape(date)}</span>')
        if action:
            header = ('<table width="100%" border="0" cellspacing="0" cellpadding="0"><tr>'
                      f'<td valign="top">{header}</td>{action}</tr></table>')
        parts.append(
            f'<table width="100%" cellspacing="0" cellpadding="9" style="background-color:{background}; '
            f'color:{foreground}; border:1px solid {accent};"><tr><td valign="top">{header}'
            f'<p>{safe_text}</p><span style="color:{muted}">Отзыв {index} · {photo_text}</span>'
            '</td></tr></table><p style="margin:4px">&nbsp;</p>'
        )
    return ''.join(parts) or '<p>Нет отзывов с текстом.</p>'


def plain(value):
    label = QLabel(str(value))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def render_reviews(browser, rows, marketplace, *, feedback_rows=(), submitted_rows=(), start_index=1):
    is_wb = getattr(marketplace, 'value', marketplace) == 'wb'
    accent = marketplace_accent(marketplace)
    dark = browser.palette().base().color().lightness() < 128
    foreground = '#e5e7eb' if dark else '#172033'
    background = '#1f2937' if dark else '#ffffff'
    muted = '#cbd5e1' if dark else '#475569'
    card_accent = ('#f0abfc' if is_wb else '#93c5fd') if dark else accent
    pill = _action_pill(browser, accent, _PILL_IMAGE) if feedback_rows else ''
    if submitted_rows:
        pill = _action_pill(browser, '#64748b', _DISABLED_PILL_IMAGE)
    browser.setHtml(review_html(rows, card_accent, foreground, background, muted,
                                feedback_rows=feedback_rows, submitted_rows=submitted_rows,
                                start_index=start_index, pill_dimensions=pill))


def review_browser(parent, rows, marketplace, *, feedback_rows=(), submitted_rows=(), start_index=1):
    browser = QTextBrowser(parent)
    browser.setOpenLinks(False)
    browser.setOpenExternalLinks(False)
    render_reviews(browser, rows, marketplace, feedback_rows=feedback_rows,
                   submitted_rows=submitted_rows, start_index=start_index)
    return browser


def show_metric_reviews(parent, title, reviews, marketplace, *, feedback_ids=(), submitted_ids=None, on_feedback=None):
    dialog = QDialog(parent)
    dialog.setWindowTitle('ReviewLens — ' + title)
    dialog.resize(740, 680)
    layout = QVBoxLayout(dialog)
    brand = getattr(marketplace, 'value', marketplace)
    accent = marketplace_accent(marketplace)
    heading = plain(('Wildberries' if brand == 'wb' else 'ReviewLens') + ' · ' + title)
    heading.setStyleSheet('background: ' + accent + '; color: white; font-weight: 700; padding: 9px; border-radius: 6px;')
    layout.addWidget(heading)
    blank, counts, rows = summarize_reviews(reviews)
    layout.addWidget(plain(f'Отзывов, учтённых в показателе: {len(reviews)}'))
    ratings = ', '.join(f'{star}★ — {counts[star]}' for star in range(5, 0, -1))
    if counts[None]:
        ratings += f', без оценки — {counts[None]}'
    layout.addWidget(plain(f'Количество отзывов без текста: {blank}\n{ratings}'))
    feedback_rows = {i: review for i, (review, _) in enumerate(rows, 1)
                     if on_feedback is not None and getattr(review, 'id', None) in feedback_ids}
    submitted_ids = submitted_ids if submitted_ids is not None else set()
    submitted = {i for i, review in feedback_rows.items() if review.id in submitted_ids}
    browser = review_browser(dialog, rows, marketplace, feedback_rows=feedback_rows, submitted_rows=submitted)
    browser.setObjectName('metricReviewList')

    def open_feedback(url):
        key = url.path()
        if url.scheme() == 'review-feedback' and key.isascii() and key.isdecimal():
            number = int(key)
            review = feedback_rows.get(number)
            if review is not None and review.id not in submitted_ids and on_feedback(dialog, review, number):
                submitted_ids.add(review.id)
                submitted.add(number)
                scroll = browser.verticalScrollBar()
                position = scroll.value()
                render_reviews(browser, rows, marketplace, feedback_rows=feedback_rows, submitted_rows=submitted)
                scroll.setValue(position)

    browser.anchorClicked.connect(open_feedback)
    layout.addWidget(browser, 1)
    close = QPushButton('Закрыть')
    close.clicked.connect(dialog.accept)
    layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
    dialog.exec()
