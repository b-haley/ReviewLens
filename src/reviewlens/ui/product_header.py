"""Product information panel with bounded loading from storefront CDNs."""
import re
from html import escape

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QToolTip,
    QVBoxLayout,
)

from reviewlens.marketplaces.live.observations import safe_image
from reviewlens.ui.card_assessment import SUSPICIOUS_COLOR, assessment


def display_sku(card):
    sku = getattr(card, 'product_sku', None)
    if isinstance(sku, int) and sku > 0:
        return str(sku)
    value = str(getattr(card.result, 'external_card_id', '') or '')
    match = re.fullmatch(r'(?:dom:pool:wb:|live:sku:)?([0-9]+)', value)
    return match.group(1) if match else ''


def product_link(market, sku):
    if not sku or not sku.isascii() or not sku.isdecimal():
        return ''
    if market == 'wb':
        return f'https://www.wildberries.ru/catalog/{sku}/detail.aspx'
    return ''


def product_header(card, marketplace=None):
    frame = QFrame()
    frame.setProperty('role', 'metric')
    layout = QHBoxLayout(frame)
    info = getattr(card, 'product_metadata', None) or {}
    photo = QLabel('Фото недоступно')
    photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
    photo.setWordWrap(True)
    photo.setFixedSize(110, 125)
    layout.addWidget(photo)
    details = QVBoxLayout()
    market = getattr(marketplace, 'value', '')
    if market == 'wb':
        brand = QLabel('WILDBERRIES')
        brand.setStyleSheet('font-weight: 800; color: white; padding: 5px; border-radius: 5px; background: ' + '#a72bc5')
        details.addWidget(brand)
    sku = display_sku(card)
    href = product_link(market, sku) if getattr(card, 'source', 'synthetic') != 'synthetic' else ''
    title = QLabel()
    title.setWordWrap(True)
    title.setTextFormat(Qt.TextFormat.RichText)
    title.setText('<b>' + escape(str(info.get('title') or card.title)) + '</b>' + (f' <a href="{href}" style="color:#1746a2; background-color:#eaf2ff; font-weight:700; text-decoration:underline">(ссылка)</a>' if href else ''))
    title.setOpenExternalLinks(bool(href))
    details.addWidget(title)
    metadata_row = QHBoxLayout()
    metadata_row.setContentsMargins(0, 0, 0, 0)
    metadata_row.setSpacing(12)
    variant_price = QVBoxLayout()
    variant_price.setContentsMargins(0, 0, 0, 0)
    selected = getattr(card, 'selected_variant', None) or info.get('variant') or 'не подтверждён'
    for value in ('Вариант: ' + selected, 'Цена: ' + (info.get('price') or 'не получена')):
        text = QLabel(str(value))
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        variant_price.addWidget(text)
    metadata_row.addLayout(variant_price, 1)
    if sku:
        sku_row = QHBoxLayout()
        sku_row.setContentsMargins(0, 0, 0, 0)
        sku_row.setSpacing(4)
        sku_row.addWidget(QLabel('Артикул:'))
        number = QPushButton(sku)
        number.setObjectName('productSku')
        number.setToolTip('Скопировать артикул')
        copy = QToolButton()
        copy.setObjectName('copyProductSku')
        copy.setText('⧉')
        copy.setAccessibleName('Копировать артикул')
        copy.setToolTip('Скопировать артикул')
        def copy_sku(button):
            QApplication.clipboard().setText(sku)
            QToolTip.showText(button.mapToGlobal(button.rect().bottomLeft()), 'Артикул скопирован', button, msecShowTime=1700)

        for button in (number, copy):
            button.clicked.connect(lambda checked=False, button=button: copy_sku(button))
        sku_row.addWidget(number)
        sku_row.addWidget(copy)
        metadata_row.addLayout(sku_row)
        metadata_row.setAlignment(sku_row, Qt.AlignmentFlag.AlignVCenter)
    details.addLayout(metadata_row)
    text, color, reason = assessment(card)
    verdict = QLabel(text)
    verdict.setTextFormat(Qt.TextFormat.PlainText)
    verdict.setWordWrap(True)
    foreground = '#172033' if color == SUSPICIOUS_COLOR else 'white'
    verdict.setStyleSheet(f'color: {foreground}; background: {color}; border-radius: 7px; padding: 8px; font-weight: 700;')
    verdict.setToolTip(reason + ' Эвристическая оценка, а не подтверждение подлинности.')
    details.addWidget(verdict)
    layout.addLayout(details, 1)
    url = safe_image(info.get('image_url'))
    if url and getattr(card, 'image_online', False):
        manager = QNetworkAccessManager(frame)
        request = QNetworkRequest(QUrl(url))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = manager.get(request)
        data = bytearray()
        timer = QTimer(frame)
        timer.setSingleShot(True)
        timer.timeout.connect(reply.abort)
        timer.start(8000)
        def consume():
            data.extend(bytes(reply.readAll()))
            if len(data) > 4_000_000:
                reply.abort()
        def finished():
            timer.stop()
            consume()
            if reply.error() == QNetworkReply.NetworkError.NoError and len(data) <= 4_000_000:
                pixmap = QPixmap()
                if pixmap.loadFromData(bytes(data)):
                    photo.setPixmap(pixmap.scaled(photo.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            reply.deleteLater()
        reply.readyRead.connect(consume)
        reply.finished.connect(finished)
    return frame
