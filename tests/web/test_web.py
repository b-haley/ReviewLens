import asyncio
import shutil
import time
from pathlib import Path

import pytest

from reviewlens.application.analysis_service import AnalysisService
from reviewlens.config.loader import load_settings

pytest.importorskip('fastapi')
from fastapi.testclient import TestClient

from reviewlens.presentation.web.app import create_app

ROOT = Path(__file__).resolve().parents[2]
HEADERS = {'X-ReviewLens-Client': 'web'}


@pytest.fixture
def project(tmp_path):
    for path in (ROOT / 'config').rglob('*.example'):
        dest = tmp_path / path.relative_to(ROOT).with_suffix('')
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    shutil.copytree(ROOT / 'tests/fixtures', tmp_path / 'tests/fixtures')
    return tmp_path


def wait(client, run_id):
    for _ in range(150):
        state = client.get(f'/api/v1/analyses/{run_id}').json()
        if state['status'] in {'completed', 'partial', 'failed', 'cancelled'}:
            return state
        time.sleep(0.05)
    pytest.fail('Task did not reach a terminal state')


def test_demo_real_core(project):
    with TestClient(create_app(project, hosts=('testserver',), password='', allow_live=False)) as client:
        assert client.get('/').status_code == 200
        assert client.get('/static/app.js').status_code == 200
        icon = client.get('/static/favicon.png')
        assert icon.headers['content-type'] == 'image/png' and icon.content.startswith(b'\x89PNG')
        assert client.get('/healthz').json() == {'status': 'ok'}
        assert client.get('/api/v1/marketplaces').json()['items'][0]['id'] == 'wb'
        body = {'marketplace': 'wb', 'value': 'Demo headphones', 'card_limit': 1, 'review_limit': 100}
        r = client.post('/api/v1/analyses', json=body, headers=HEADERS)
        assert r.status_code == 202, r.text
        run_id = r.json()['id']
        state = wait(client, run_id)
        assert state['status'] in {'completed', 'partial'}, state
        result = client.get(f'/api/v1/analyses/{run_id}/result').json()
        assert result['source'] == 'synthetic' and result['cards']
        assert 'review_evidence' not in result['cards'][0]
        view = client.get(f'/api/v1/analyses/{run_id}/dashboard').json()
        assert view['cards'][0]['overview'][0]['title'] == 'Индекс оригинальности'
        assert view['cards'][0]['overview'][1]['title'] == 'Выраженность аномалий'
        assert view['cards'][0]['assessment']['title']
        assert view['cards'][0]['product']['title'] == result['cards'][0]['title']
        assert view['cards'][0]['product']['image'] is None
        assert 'qualitative' in view['cards'][0]['overview'][0]
        assert client.get('/api/v1/runtime').json()['browser_mode'] == 'disabled'
        for fmt in ('json', 'html', 'xlsx'):
            out = client.get(f'/api/v1/analyses/{run_id}/export?format={fmt}')
            assert out.status_code == 200, out.text
            assert 'attachment' in out.headers['content-disposition']
        assert client.post('/api/v1/analyses/clear', json={}, headers=HEADERS).status_code == 200
        assert client.get('/api/v1/analyses').json() == []


def test_security_and_validation(project):
    body = {'marketplace': 'wb', 'value': 'Demo headphones'}
    with TestClient(create_app(project, hosts=('testserver',), password='x'*32, allow_live=False)) as client:
        client.auth = ('reviewlens', 'x'*32)
        assert client.get('/', auth=('wrong', 'bad')).status_code == 401
        assert client.get('/', headers={'Host': 'evil.invalid'}).status_code == 400
        assert client.post('/api/v1/analyses', json=body).status_code == 403
        for invalid in ({'marketplace': 'unknown'}, {'value': 'https://127.0.0.1/'},
                        {'review_limit': 501}, {'live': True}, {'show_browser': True}):
            assert client.post('/api/v1/analyses', json=body | invalid, headers=HEADERS).status_code == 422
        assert client.post('/api/v1/analyses', json={'value': 'a'*5000}, headers=HEADERS).status_code == 413


def test_metric_reviews_and_feedback_are_scoped_to_the_result(project, monkeypatch):
    from dataclasses import replace
    from unittest.mock import Mock
    from uuid import uuid4

    from reviewlens.analysis.absa import Prediction
    from reviewlens.analysis.content_metrics import ContentMetrics
    from reviewlens.domain.entities.review import ReviewRevision

    review = ReviewRevision(uuid4(), 1, uuid4(), 'test', 'v1', rating=2, text_original='Complaint test@example.com')
    prediction = Prediction({'quality': 'negative'}, frozenset(), False)
    metric = 'quality_issue_ratio'

    class EvidenceAnalysis(AnalysisService):
        async def analyze(self, *args, **kwargs):
            report = await super().analyze(*args, **kwargs)
            card = replace(
                report.cards[0], product_sku=123,
                content_metrics=ContentMetrics(1, 1, 0, None, 1, 0, 'absa', 'fixture',
                                               head_counts={'quality': {'negative': 1}}),
                review_evidence={(-1, metric): (review,)}, review_model_decisions={review.id: prediction},
            )
            return replace(report, cards=(card,))

    persist = Mock()
    monkeypatch.setattr('reviewlens.presentation.web.app.save_review_feedback_blocking', persist)
    with TestClient(create_app(project, analysis=EvidenceAnalysis(project), hosts=('testserver',),
                               password='x'*32, allow_live=False)) as client:
        client.auth = ('reviewlens', 'x'*32)
        job = client.post('/api/v1/analyses', json={'marketplace': 'wb', 'value': 'Demo headphones'},
                          headers=HEADERS).json()
        run_id = job['id']
        assert wait(client, run_id)['has_result']
        base = f'/api/v1/analyses/{run_id}'
        dashboard = client.get(f'{base}/dashboard').json()
        assert any(m['key'] == metric and m['review_scope'] == -1 for m in dashboard['cards'][0]['content'])
        evidence = f'{base}/cards/0/metrics/-1/{metric}/reviews'
        row = client.get(evidence).json()['reviews'][0]
        assert row['can_correct'] and not row['submitted']
        assert 'test@example.com' not in row['text']
        assert client.get(evidence, auth=('bad', 'bad')).status_code == 401
        assert client.get(f'{base}/cards/0/metrics/-1/quality_positive_ratio/reviews').status_code == 404
        correction = f'{evidence}/{review.id}/feedback'
        assert client.post(correction, json={'labels': {'quality': 'invalid'}}, headers=HEADERS).status_code == 422
        payload = {'labels': {'quality': 'positive'}}
        assert client.post(f'{evidence}/{uuid4()}/feedback', json=payload, headers=HEADERS).status_code == 404
        assert client.post(correction, json=payload, headers=HEADERS).json() == {'status': 'saved'}
        assert client.post(correction, json=payload, headers=HEADERS).json() == {'status': 'saved'}
        assert client.get(evidence).json()['reviews'][0]['submitted']
        persist.assert_called_once()
        assert persist.call_args.args[1].labels['quality'] == 'positive'
        assert persist.call_args.args[1].prediction == prediction


def test_running_cancellation(project):

    class Slow(AnalysisService):
        async def analyze(self, request, progress, **kwargs):
            progress('started')
            await asyncio.sleep(30)

    with TestClient(create_app(project, analysis=Slow(project), settings=load_settings(project),
                              hosts=('testserver',), password='', allow_live=False)) as client:
        r = client.post('/api/v1/analyses', json={'marketplace': 'wb', 'value': 'demo'}, headers=HEADERS)
        run_id = r.json()['id']
        for _ in range(50):
            if client.get(f'/api/v1/analyses/{run_id}').json()['status'] == 'running':
                break
            time.sleep(.02)
        client.post(f'/api/v1/analyses/{run_id}/cancel', json={}, headers=HEADERS)
        assert wait(client, run_id)['status'] == 'cancelled'


def test_web_headless_contract(project, monkeypatch):
    monkeypatch.setenv('REVIEWLENS_WEB_INTERACTIVE', '1')
    captured = []

    class Capture(AnalysisService):
        async def analyze(self, request, progress, **kwargs):
            captured.append(request)
            raise RuntimeError('Intentional offline test')

    body = {'marketplace': 'wb', 'value': 'https://www.wildberries.ru/catalog/123/detail.aspx',
            'live': True, 'collection_mode': 'headless'}
    with TestClient(create_app(project, analysis=Capture(project), hosts=('testserver',),
                              password='', allow_live=True, allow_headless=True, runtime=FakeRuntime())) as client:
        caps = client.get('/api/v1/marketplaces').json()
        assert caps['headless_enabled'] and not caps['interactive_enabled']
        assert client.post('/api/v1/analyses', json=body | {'interactive': True}, headers=HEADERS).status_code == 422
        result = client.post('/api/v1/analyses', json=body, headers=HEADERS)
        assert result.status_code == 202, result.text
        wait(client, result.json()['id'])
        assert len(captured) == 1
        assert captured[0].source_mode == 'headless' and not captured[0].show_browser
    with TestClient(create_app(project, hosts=('testserver',), password='', allow_live=True,
                              allow_headless=False, runtime=FakeRuntime())) as client:
        assert client.post('/api/v1/analyses', json=body, headers=HEADERS).status_code == 422


def test_headless_request_config(project, monkeypatch):
    from reviewlens.application.dto import AnalysisRequest
    from reviewlens.collection.marketplaces.wb import dom_pool, live_flow
    from reviewlens.domain.enums import Marketplace

    captured = []

    async def fake_dom(root, request, settings, cfg, *args, **kwargs):
        captured.append(cfg)
        return 'offline test'

    monkeypatch.setattr(dom_pool, 'analyze_dom_request', fake_dom)
    request = AnalysisRequest(Marketplace.WB, 'https://www.wildberries.ru/catalog/123/detail.aspx',
                              True, 1, 100, live=True, source_mode='headless', show_browser=False)
    assert asyncio.run(live_flow.analyze_live(project, request, load_settings(project), lambda _: None)) == 'offline test'
    assert captured[0].headless and captured[0].source_mode == 'browser'
    assert captured[0].max_captcha_presentations == 0


class FakeRuntime:
    ready = False

    async def start(self):
        self.ready = True

    async def close(self):
        self.ready = False

    async def execute(self, operation):
        return await operation(None)


@pytest.mark.parametrize(('visible', 'desktop'), [(False, False), (True, False), (True, True)])
def test_runtime_lifecycle_and_reuse(project, monkeypatch, visible, desktop):
    from unittest.mock import AsyncMock, Mock

    import playwright.async_api

    from reviewlens.collection.marketplaces.wb.transport import (
        SERVER_BROWSER,
        SERVER_BROWSER_CONTEXT,
        browser_lease,
    )
    from reviewlens.presentation.web import runtime as web_runtime

    events = []

    class Browser:
        new_context = AsyncMock(return_value=Mock(route=AsyncMock(), new_page=AsyncMock()))

        def is_connected(self):
            return True

        async def close(self):
            events.append('browser closed')

    browser = Browser()
    absa = Mock(is_ready=True)

    async def launch(**kwargs):
        assert kwargs['headless'] is not visible
        events.append(('launch', id(asyncio.get_running_loop())))
        return browser

    async def predict(texts, progress):
        events.append(('warmup', id(asyncio.get_running_loop())))

    driver = Mock(chromium=Mock(launch=AsyncMock(side_effect=launch)), stop=AsyncMock())
    monkeypatch.setattr(playwright.async_api, 'async_playwright', lambda: Mock(start=AsyncMock(return_value=driver)))
    monkeypatch.setattr(web_runtime, 'AbsaRuntime', lambda root: absa)
    monkeypatch.setattr(web_runtime, 'AbsaService', lambda root, worker: Mock(predict=AsyncMock(side_effect=predict)))

    async def check():
        runtime = web_runtime.WarmRuntime(project, load_settings(project), live=True,
                                          headless=True, visible=visible, desktop=desktop)
        await runtime.start()
        worker_loop = events[0][1]
        try:
            assert events == [('launch', worker_loop), ('warmup', worker_loop)]
            assert runtime.ready and runtime.absa_ready
            assert browser.new_context.await_count == int(visible)
            if visible:
                runtime.browser_context.new_page.assert_awaited_once()
                options = {} if desktop else {'service_workers': 'block', 'accept_downloads': False}
                browser.new_context.assert_awaited_once_with(**options)

            async def operation(worker):
                assert worker is absa
                assert SERVER_BROWSER.get() is browser
                assert SERVER_BROWSER_CONTEXT.get() is runtime.browser_context
                async with browser_lease(True) as leased:
                    assert leased is browser
                return id(asyncio.get_running_loop())

            assert await runtime.execute(operation) == worker_loop
            assert await runtime.execute(operation) == worker_loop
            assert len(events) == 2
        finally:
            await runtime.close()
        assert events[-1] == 'browser closed'
        absa.close.assert_called_once()
        driver.stop.assert_awaited_once()
        assert not runtime.ready

    asyncio.run(check())


def test_browser_request_filter():
    from reviewlens.collection.marketplaces.wb.transport import web_resource_allowed

    assert web_resource_allowed('https://www.wildberries.ru/catalog/123/detail.aspx')
    assert web_resource_allowed('https://basket-01.wbbasket.ru/x')
    for url in ('http://127.0.0.1/', 'https://169.254.169.254/', 'https://wb.ru.evil.example/',
                'https://card.wb.ru/x', 'https://evil.example/x', 'https://wb.ru:1234/x'):
        assert not web_resource_allowed(url)


def test_startup_failure_releases_resources(project, monkeypatch):
    from reviewlens.presentation.web.runtime import WarmRuntime

    async def broken(self):
        raise RuntimeError('missing model')

    monkeypatch.setattr(WarmRuntime, '_prepare', broken)
    runtime = WarmRuntime(project, load_settings(project), live=True, headless=False)
    with pytest.raises(RuntimeError, match='missing model'), TestClient(create_app(
            project, hosts=('testserver',), password='', allow_live=True, runtime=runtime)):
        pass
    assert runtime.closed and not runtime.ready


@pytest.mark.parametrize(('visible', 'browser_enabled', 'expected'), [
    (None, True, 'visible'),
    ('0', True, 'headless'),
    ('1', False, 'disabled'),
])
def test_server_browser_visibility(project, monkeypatch, visible, browser_enabled, expected):
    if visible is None:
        monkeypatch.delenv('REVIEWLENS_WEB_VISIBLE', raising=False)
    else:
        monkeypatch.setenv('REVIEWLENS_WEB_VISIBLE', visible)
    monkeypatch.setenv('REVIEWLENS_WEB_SERVER', '1')
    password = 'x' * 32
    with TestClient(create_app(project, hosts=('testserver',), password=password, allow_live=True,
                              allow_headless=browser_enabled, runtime=FakeRuntime())) as client:
        assert client.get('/api/v1/runtime', auth=('reviewlens', password)).json()['browser_mode'] == expected


def test_498_stays_terminal_and_reports_reason(project):
    from reviewlens.collection.marketplaces.wb.contracts import AccessDenied

    calls = []

    class Denied(AnalysisService):
        async def analyze(self, request, progress, **kwargs):
            calls.append(request)
            progress('Серверный Chromium: изолированная вкладка открыта.')
            raise AccessDenied('HTTP 498: collection stopped')

    body = {'marketplace': 'wb', 'value': '123', 'live': True, 'collection_mode': 'headless'}
    with TestClient(create_app(project, analysis=Denied(project), hosts=('testserver',), password='',
                              allow_live=True, allow_headless=True, runtime=FakeRuntime())) as client:
        run = client.post('/api/v1/analyses', json=body, headers=HEADERS).json()['id']
        state = wait(client, run)
        assert state['status'] == 'failed' and state['message'] == 'HTTP 498: collection stopped'
        assert len(calls) == 1
        assert client.get(f'/api/v1/analyses/{run}/dashboard').status_code == 409


def test_local_saved_snapshot_api(project):
    import json
    from datetime import UTC, datetime

    folder = project / "var/diagnostics/dom-pools"
    folder.mkdir(parents=True)
    rows = [{"text": "Хороший товар", "rating": 5} for _ in range(10)]
    data = {"schema_version": 1, "observation_version": 4, "marketplace": "wb", "page_sku": 123,
            "scope": "wb_all", "sort_policy": "page_default", "observed_at": datetime.now(UTC).isoformat(),
            "title": "Saved product", "count": len(rows), "reviews": rows}
    (folder / "wb-123-test.json").write_text(json.dumps(data), encoding="utf-8")
    with TestClient(create_app(project, hosts=('testserver',), password='', allow_live=True,
                              runtime=FakeRuntime())) as client:
        body = {'marketplace': 'wb', 'value': '123', 'live': True, 'collection_mode': 'saved', 'review_limit': 8}
        response = client.post('/api/v1/analyses', json=body, headers=HEADERS)
        assert response.status_code == 202, response.text
        run_id = response.json()['id']
        state = wait(client, run_id)
        assert state['status'] == 'partial', state
        result = client.get(f'/api/v1/analyses/{run_id}/result').json()
        assert result['cards'][0]['reviews'] == 8
        assert result['cards'][0]['source'] == 'saved-dom'
        assert 'новых отзывов не получено' in result['warning']


@pytest.mark.parametrize('value', ['123', 'https://www.wildberries.ru/catalog/123/detail.aspx'])
def test_preview_reuses_open_reviews_for_selected_variant(project, monkeypatch, value):
    from dataclasses import replace
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from reviewlens.application.dto import AnalysisReport
    from reviewlens.collection.marketplaces.wb.wb_variants import ReviewVariant
    from reviewlens.presentation.web import preview

    events = []
    absa = object()

    class Runtime(FakeRuntime):
        async def execute(self, operation):
            events.append('execute')
            return await operation(absa)

    main_photo = 'https://basket-01.wbbasket.ru/main.webp'
    metadata = f'<script type="application/ld+json">{{"@type":"Product","sku":123,"image":"{main_photo}"}}</script>'
    page = SimpleNamespace(
        url='https://www.wildberries.ru/catalog/123/feedbacks', is_closed=lambda: False,
        locator=Mock(return_value=SimpleNamespace(evaluate_all=AsyncMock(return_value=metadata))),
    )
    variant = ReviewVariant(456, 'Синий', 'https://basket-01.wbbasket.ru/x')
    snapshot = {'variant_sku': variant.sku}

    async def open_reviews(root, cfg, market, sku, provided, limit, progress, *, prepare):
        assert cfg.headless and sku == 123 and provided == value and limit is None
        events.append('open')
        try:
            assert await prepare(page, lambda: None) == (variant, 23)
            return snapshot
        finally:
            events.append('close')

    async def read_variants(current, *, wait_seconds):
        assert current is page
        assert wait_seconds > 0
        return (variant,)

    async def choose(current, sku, *, guard, timeout):
        assert current is page and sku == variant.sku
        guard()
        events.append('select')

    async def analyze(root, request, settings, market, sku, progress, actual, seconds, *, absa_runtime):
        assert actual is snapshot and absa_runtime is absa and seconds >= 0
        assert request.value == value and request.review_limit == 23
        events.append('analyze')
        return replace(AnalysisReport(market, 'test', ()), source='live')

    monkeypatch.setattr(preview, 'collect_pool', open_reviews)
    monkeypatch.setattr(preview, 'variants_on_page', read_variants)
    monkeypatch.setattr(preview, 'choose_variant', choose)
    monkeypatch.setattr(preview, 'analyze_dom_snapshot', analyze)
    with TestClient(create_app(project, hosts=('testserver',), password='', allow_live=True,
                              allow_headless=True, runtime=Runtime())) as client:
        body = {'marketplace': 'wb', 'value': value}
        opened = client.post('/api/v1/preview', json=body, headers=HEADERS)
        assert opened.status_code == 202
        preview_id = opened.json()['id']
        for _ in range(100):
            state = client.get(f'/api/v1/preview/{preview_id}')
            assert state.status_code == 200, state.text
            if state.json()['variants'] is not None:
                break
            time.sleep(.02)
        assert state.json()['variants'] == [
            {'sku': '456', 'title': 'Синий', 'image': 'https://basket-01.wbbasket.ru/x'}
        ]
        assert state.json()['product_image'] == main_photo
        assert events == ['execute', 'open']
        analysis = body | {'preview_id': preview_id, 'variant_sku': '456', 'live': True, 'review_limit': 23}
        for patch, expected in (({'value': '789'}, 409), ({'variant_sku': '789'}, 422)):
            response = client.post('/api/v1/analyses', json=analysis | patch, headers=HEADERS)
            assert response.status_code == expected
        accepted = client.post('/api/v1/analyses', json=analysis, headers=HEADERS)
        assert accepted.status_code == 202, accepted.text
        run_id = accepted.json()['id']
        assert wait(client, run_id)['status'] == 'completed'
        assert client.get(f'/api/v1/analyses/{run_id}/result').json()['source'] == 'live'
        assert client.get(f'/api/v1/preview/{preview_id}').status_code == 404
        assert events == ['execute', 'open', 'select', 'close', 'analyze']


def test_closing_preview_releases_reviews_tab(project, monkeypatch):
    from threading import Event

    from reviewlens.presentation.web import preview

    opened, closed = Event(), Event()

    async def collect(*args, **kwargs):
        opened.set()
        try:
            await asyncio.sleep(30)
        finally:
            closed.set()

    monkeypatch.setattr(preview, 'collect_pool', collect)
    with TestClient(create_app(project, hosts=('testserver',), password='', allow_live=True,
                              allow_headless=True, runtime=FakeRuntime())) as client:
        response = client.post('/api/v1/preview', json={'marketplace': 'wb', 'value': '123'}, headers=HEADERS)
        assert response.status_code == 202 and opened.wait(2)
        assert client.delete(f"/api/v1/preview/{response.json()['id']}").status_code == 204
        assert closed.is_set()


def test_preview_stops_on_final_498_and_next_request_waits(project, monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from reviewlens.collection.marketplaces.wb.transport import (
        DENIED,
        SERVER_BROWSER,
        Transport,
    )
    from reviewlens.domain.enums import Marketplace

    url = 'https://www.wildberries.ru/catalog/123/detail.aspx'
    page = Mock(goto=AsyncMock(return_value=Mock(status=498, url=url, headers={'retry-after': '120'})))
    context = Mock(new_page=AsyncMock(return_value=page), route=AsyncMock(), close=AsyncMock())
    browser = Mock(new_context=AsyncMock(return_value=context))
    recovery = AsyncMock(return_value=None)
    monkeypatch.setattr(Transport, 'observe_document_recovery', recovery)

    class Runtime(FakeRuntime):
        async def execute(self, operation):
            token = SERVER_BROWSER.set(browser)
            try:
                return await operation(None)
            finally:
                SERVER_BROWSER.reset(token)

    try:
        with TestClient(create_app(project, hosts=('testserver',), password='', allow_live=True,
                                  allow_headless=True, runtime=Runtime())) as client:
            body = {'marketplace': 'wb', 'value': '123'}
            opened = client.post('/api/v1/preview', json=body, headers=HEADERS)
            assert opened.status_code == 202
            for _ in range(100):
                result = client.get(f"/api/v1/preview/{opened.json()['id']}")
                if result.status_code != 200:
                    break
                time.sleep(.02)
            assert result.status_code == 502
            assert result.json()['detail'] == 'HTTP 498: итоговый доступ к странице не подтверждён; см. журнал'
            recovery.assert_awaited_once()
            page.goto.assert_awaited_once()
            page.reload.assert_not_called()
            assert page.goto.await_args.args == (url,)
            context.close.assert_awaited_once()
            assert client.get('/api/v1/runtime').json()['wb_pause_seconds'] > 0

            next_preview = client.post('/api/v1/preview', json=body, headers=HEADERS)
            assert next_preview.status_code == 202
            next_url = f"/api/v1/preview/{next_preview.json()['id']}"
            for _ in range(100):
                waiting = client.get(next_url).json()
                if 'Пауза' in waiting['message']:
                    break
                time.sleep(.02)
            assert waiting['variants'] is None and 'HTTP 498' in waiting['message']
            browser.new_context.assert_awaited_once()
            assert client.delete(next_url).status_code == 204
    finally:
        DENIED.pop(Marketplace.WB, None)
