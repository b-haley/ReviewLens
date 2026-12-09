"""Offline regression tests for desktop UI layout."""

import os
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QLabel

from reviewlens.ui.visuals import (
    StartupSpinner,
    StatisticsPanel,
    StatusLabel,
    apply_theme,
    clean_text,
)


@pytest.fixture(scope='module')
def qt_app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    return QApplication.instance() or QApplication([])


def test_text_repair():
    plain = 'Отзывы на товар'
    garbled = plain.encode('utf-8').decode('cp1251')
    assert clean_text(garbled) == plain
    assert clean_text(plain) == plain
    assert clean_text('Частично— DOM-PICSP±P°CSTP°; P|P»P>PSP°C, P|PµP°PIC') == (
        'Частично — Сообщение повреждено. Проверьте журнал сбора.'
    )


def test_status_label(qt_app):
    widget = StatusLabel()
    widget.setText('Ошибка— P|P»P>PSP°C, P|PµP°PIC')
    assert 'Сообщение повреждено' in widget.text()
    widget.close()


def test_theme(qt_app):
    old_palette = qt_app.palette()
    old_stylesheet = qt_app.styleSheet()
    try:
        apply_theme(True)
        assert qt_app.palette().color(QPalette.ColorRole.Window).lightness() < 128
        apply_theme(False)
        assert qt_app.palette().color(QPalette.ColorRole.Window).lightness() > 128
    finally:
        qt_app.setPalette(old_palette)
        qt_app.setStyleSheet(old_stylesheet)


def test_dashboard_preserves_statistics(qt_app):
    group = SimpleNamespace(model=('Test',), sample_size=10, score=75, confidence=0.8,
                            coverage=0.9, reason='insufficient_reviews', features={
                                'exact_duplicate_ratio': SimpleNamespace(value=0.2),
                                'semantic_cluster_count': SimpleNamespace(value=3),
                            })
    card = SimpleNamespace(title='Test', reviews=10, variants=1, source='live', exhausted=False,
                           source_pool=30, source_total=40, unattributed=2, other_sku=3,
                           collected_at='2026-12-01', captcha_presentations=1, stop_reason='limit',
                           result=SimpleNamespace(score=75, unknown_reviews=0, groups=(group,), external_card_id='123'))
    panel = StatisticsPanel({'exact_duplicate_ratio': 'Точные дубликаты'})
    panel.show_card(card)
    texts = {label.text() for label in panel.widget().findChildren(QLabel)}
    # Collection metadata is intentionally removed from the dashboard.
    assert "Общий пул WB" not in texts
    assert "Заявлено отзывов" not in texts

    # Statistical metrics must remain available.
    assert "Точные дубликаты" in texts
    assert any(
        value == "20.0%" or value.startswith("20.0% (")
        for value in texts
    )
    assert any('совпадающим текстом' in text for text in texts)
    panel.clear_card()
    panel.close()


def test_statistics_spinner_is_active_only_while_loading(qt_app):
    panel = StatisticsPanel({})
    panel.show()
    try:
        panel.show_loading()
        qt_app.processEvents()
        spinner = panel.widget().findChild(StartupSpinner)
        assert spinner.isVisible() and spinner.timer.isActive()
        panel.show_loading()
        assert panel.widget().findChild(StartupSpinner) is spinner
        panel.show_message('Ошибка анализа')
        assert panel.widget().findChild(StartupSpinner) is None
    finally:
        panel.close()
