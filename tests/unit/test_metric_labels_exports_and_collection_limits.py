"""Offline checks for metric labels, collapsed sections, and spreadsheet exports."""

import os
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from reviewlens.reporting.named_export import report_folder_name, write_xlsx
from reviewlens.ui.visuals import NEUTRAL, StatisticsPanel, metric_assessment


@pytest.fixture(scope='module')
def qt_app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    return QApplication.instance() or QApplication([])


def test_metric_assessments():
    assert metric_assessment('Индекс оригинальности', 81) == ('Высокая оригинальность', '#16A34A')
    assert metric_assessment('Индекс оригинальности', 80)[0] == 'Средняя оригинальность'
    assert metric_assessment('Выраженность аномалий', 10)[1] == '#16A34A'
    assert metric_assessment('Выраженность аномалий', 90)[1] == '#DC2626'
    assert metric_assessment('Оценки 5★', 95, 'five_star_ratio')[1] == '#16A34A'
    assert metric_assessment('Оригинальность', None)[1] == NEUTRAL


def test_removed_coverage(qt_app):
    card = SimpleNamespace(title='Test', reviews=10, variants=1, exhausted=False,
                           result=SimpleNamespace(score=10, unknown_reviews=0, groups=(), external_card_id='123'))
    panel = StatisticsPanel({})
    panel.show_card(card)
    assert not any('Качество и охват сбора' in b.text() for b in panel.widget().findChildren(QPushButton))
    assert not any('100 − Score' in w.text() for w in panel.widget().findChildren(QLabel))
    panel.close()


def test_windows_report_name():
    assert report_folder_name('Товар / модель: 1', datetime(2026, 12, 1, 14, 1, 2, tzinfo=UTC)) == 'Товар модель 1 - 2026-12-01 - 14-01-02'
    assert report_folder_name('CON.txt', datetime(2026, 12, 1, tzinfo=UTC)).startswith('_CON.txt - ')


def test_xlsx_is_real_and_text_is_not_formula(tmp_path):
    csv_path = tmp_path / 'report.csv'
    target = tmp_path / 'report.xlsx'
    csv_path.write_text('title;score\n"=1+1";12\n"Модель & товар";34\n', encoding='utf-8-sig')
    write_xlsx(csv_path, target)
    ns = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with ZipFile(target) as book:
        assert '[Content_Types].xml' in book.namelist()
        assert book.testzip() is None
        root = ElementTree.fromstring(book.read('xl/worksheets/sheet1.xml'))
        assert root.find('.//x:c[@r="A2"]/x:is/x:t', ns).text == '=1+1'
        assert root.find('.//x:c[@r="A3"]/x:is/x:t', ns).text == 'Модель & товар'
        assert root.find('.//x:f', ns) is None


@pytest.mark.asyncio
async def test_all_reviews_retains_pages_on_denial(monkeypatch):
    from reviewlens.domain.enums import Marketplace
    from reviewlens.marketplaces.live.contracts import (
        AccessDenied,
        wb_products,
        wb_reviews,
    )
    from reviewlens.marketplaces.live.source import Storefront
    from reviewlens.ui.service import AnalysisRequest

    if 'all_reviews' not in AnalysisRequest.__dataclass_fields__:
        pytest.skip('UI-only installation')
    product = wb_products({'products': [{'id': 42, 'root': 10, 'name': 'Test'}]})[0]
    transport = SimpleNamespace(cfg=None, market=Marketplace.WB, budget=[0], progress=lambda _: None,
                                trace=lambda *args, **kwargs: None)
    source = Storefront(transport)
    calls = []
    saved = []

    async def page(_product, _cursor):
        calls.append(_cursor)
        if len(calls) == 3:
            raise AccessDenied('Test denial')
        data = {'feedbacks': [{'id': f'r{len(calls)}', 'nmId': 42,
                               'createdDate': '2026-01-01T10:00:00Z', 'productValuation': 5}]}
        return replace(wb_reviews(data), next_path=f'/page/{len(calls)}', exhausted=False)

    async def save(batch):
        saved.append(batch)

    monkeypatch.setattr(source, 'page', page)
    batch = await source.collect(product, None, 10, save)
    assert len(calls) == 3
    assert len(batch.reviews) == 2
    assert not batch.exhausted and batch.stop_reason == 'AccessDenied'
    assert saved[-1].reviews == batch.reviews


@pytest.mark.asyncio
async def test_dom_full_collection_stops_and_keeps_rows(monkeypatch):
    from reviewlens.domain.enums import Marketplace
    from reviewlens.marketplaces.live import dom_pool
    from reviewlens.ui.service import AnalysisRequest

    if 'all_reviews' not in AnalysisRequest.__dataclass_fields__:
        pytest.skip('UI-only installation')
    rows = [{'id': 'first'}, {'id': 'second'}]

    class Page:
        url = 'https://www.wildberries.ru/catalog/42/feedbacks'
        handler = None
        scrolls = 0

        def on(self, _event, handler):
            self.handler = handler

        def remove_listener(self, _event, _handler):
            self.handler = None

        def is_closed(self):
            return False

        def locator(self, _selector):
            return self

        async def count(self):
            return 0

        async def content(self):
            return '<html></html>'

        async def title(self):
            return 'Test'

        async def evaluate(self, expression, *args):
            return 0

        async def route(self, *_):
            pass

        async def unroute(self, *_):
            pass

    class Fast:
        def __init__(self):
            self.ids = []

        async def read(self, page):
            return rows, 'scope', {}

        async def count(self, page):
            return len(rows)

    page = Page()

    async def scroll_wait(*_):
        page.scrolls += 1
        page.handler(SimpleNamespace(status=403, url=page.url,
                                     request=SimpleNamespace(resource_type='xhr')))
        return 0, 0, 0

    monkeypatch.setattr(dom_pool, 'IncrementalRows', Fast)
    monkeypatch.setattr(dom_pool, 'scroll_wait', scroll_wait)
    transport = SimpleNamespace(trace=lambda *args, **kwargs: None, progress=lambda _: None,
                                deny=lambda *args, **kwargs: None,
                                cfg=SimpleNamespace(min_interval_seconds=1))
    config = dom_pool.DEFAULTS | {'interval_seconds': 0, 'max_iterations': 4}
    result = await dom_pool.collect_rendered(page, transport, Marketplace.WB, 42, None, config)
    assert result['reviews'] == rows
    assert result['count'] == 2
    assert result['stop_reason'] == 'http_403'
    assert result['coverage_confirmed'] is False
    assert page.scrolls == 1
    assert page.handler is None
