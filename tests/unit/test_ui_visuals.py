"""Offline regression tests for marketplace selection and visual score semantics."""

import os
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from reviewlens.domain.enums import Marketplace
from reviewlens.ui.visuals import (
    MarketplacePicker,
    StatisticsPanel,
    classify_input,
    originality,
    percentage,
    quality_color,
)


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize(("value", "expected"), [
    ("https://foreign.example/product/test-123/", ("invalid_url", None)),
    ("https://www.wildberries.ru/catalog/123/detail.aspx", ("url", Marketplace.WB)),
    ("https://wildberries.ru.evil.example/product/123/", ("invalid_url", None)),
    ("https://wildberries.ru@evil.example/product/123/", ("invalid_url", None)),
    ("http://www.wildberries.ru/catalog/123/detail.aspx", ("invalid_url", None)),
    ("123456", ("sku", Marketplace.WB)),
    ("джинсы мужские 50", ("query", Marketplace.WB)),
    ("", ("empty", None)),
])
def test_classify_input(value, expected):
    assert classify_input(value) == expected


def test_picker(qt_app):
    picker = MarketplacePicker()
    picker.set_input("123456")
    assert not picker.selection_error()
    assert picker.selected_markets() == (Marketplace.WB,)
    picker.set_input("джинсы")
    assert not picker.selection_error()
    assert picker.selected_markets() == (Marketplace.WB,)
    picker.set_input("https://www.wildberries.ru/catalog/123/detail.aspx")
    assert picker.selected_markets() == (Marketplace.WB,)
    assert not picker.buttons[Marketplace.WB].isEnabled()
    picker.set_input("https://foreign.example/product/123/")
    assert picker.selection_error()
    assert picker.currentData() is None
    picker.close()


def test_score_semantics():
    assert originality(80) == 20
    assert originality(15) == 85
    assert originality(None) is None
    assert originality(101) is None
    assert percentage(float("nan")) is None
    assert percentage(0.35, 100) == 35
    assert quality_color(20) == "#DC2626"
    assert quality_color(85) == "#16A34A"


def test_statistics_panel(qt_app):
    group = SimpleNamespace(model=("Model",), sample_size=10, score=75, confidence=0.8,
                            coverage=0.9, features={"exact_duplicate_ratio": SimpleNamespace(value=0.2),
                                                     "semantic_cluster_count": SimpleNamespace(value=3)})
    card = SimpleNamespace(title="Test", reviews=10, variants=1,
                           result=SimpleNamespace(score=75, unknown_reviews=0, groups=(group,)))
    panel = StatisticsPanel({})
    panel.show_card(card)
    panel.clear_card()
    panel.close()


def test_single_discovery(qt_app, monkeypatch, tmp_path):
    from reviewlens.ui.app import DiscoveryWorker, MultiDiscoveryWorker

    product = SimpleNamespace(marketplace=Marketplace.WB, sku=123)
    calls = []

    def fake_discover(worker):
        calls.append(worker.market)
        worker.products = (product,)
        worker.error = ""

    monkeypatch.setattr(DiscoveryWorker, "run", fake_discover)
    worker = MultiDiscoveryWorker(tmp_path, (Marketplace.WB,), "test", 2, None, None)
    worker.run()
    assert calls == [Marketplace.WB]
    assert worker.products == (product,)
    assert worker.error == ""
    assert not worker.warnings
