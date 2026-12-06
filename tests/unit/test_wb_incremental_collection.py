"""Offline regression tests for incremental Wildberries collection."""
import asyncio
import json
import os
import time
from types import SimpleNamespace
from typing import ClassVar

import pytest

from reviewlens.marketplaces.live.contracts import ContractError
from reviewlens.marketplaces.live.wb_fast import (
    MEDIA_URL,
    IncrementalRows,
    NetworkObserver,
    larger_cache,
    scroll_wait,
)


def row(text='review', photo=False, rid=None):
    return {'rating': 5, 'text': text, 'has_photo': photo, 'observed_id': rid}


def packet(count, updates, active=True):
    return {'count': count, 'updates': updates, 'filter_count': 1, 'active': active}


def test_incremental_delta_preserves_text_duplicates_and_updates_photos():
    collector = IncrementalRows()
    first, _, _ = collector.apply(packet(1, [[0, row(rid='r1')]]))
    assert len(first) == 1
    second, scope, diag = collector.apply(packet(2, [[0, row(photo=True, rid='r1')], [1, row(rid='r2')]]))
    assert len(second) == 2 and scope == 'wb_all'
    assert second[0]['has_photo'] is True and second[1]['has_photo'] is False
    assert second[0]['text'] == second[1]['text']
    _, _, diag2 = collector.apply(packet(2, []))
    assert diag2['parsed_cards'] == diag['parsed_cards'] == 3


def test_reordered_or_filtered_list_is_rejected():
    collector = IncrementalRows()
    collector.apply(packet(1, [[0, row(rid='r1')]]))
    with pytest.raises(ContractError):
        collector.apply(packet(1, [[0, row(rid='different')]]))
    with pytest.raises(ContractError):
        collector.apply(packet(1, [], active=False))
    with pytest.raises(ContractError):
        collector.apply(packet(0, []))


def test_media_filter_is_scoped_to_review_cdn():
    assert MEDIA_URL.match('https://feedback-06.wbbasket.ru/abc/ms.webp')
    assert MEDIA_URL.match('https://mow-feedback-uuid-06-cdn-06.geobasket.ru/abc/ms.webp')
    assert not MEDIA_URL.match('https://www.wildberries.ru/captcha/image.png')
    assert not MEDIA_URL.match('https://basket-06.wbbasket.ru/product.jpg')
    assert not MEDIA_URL.match('https://feedback-06.wbbasket.ru.evil.invalid/a.webp')


def test_larger_cache_requires_current_scope_and_freshness(tmp_path):
    folder = tmp_path / 'var/cache/dom-pools'
    folder.mkdir(parents=True)
    snapshot = {'schema_version': 1, 'observation_version': 4, 'marketplace': 'wb',
                'page_sku': 42, 'scope': 'wb_all', 'sort_policy': 'page_default', 'stop_reason': 'requested_limit',
                'count': 3, 'reviews': [row('a'), row('b'), row('c')]}
    path = folder / 'v1-wb-42-3.json'
    path.write_text(json.dumps(snapshot), encoding='utf-8')
    cached = larger_cache(tmp_path, 42, 2, 60)
    assert cached['count'] == 2 and cached['reviews'] == snapshot['reviews'][:2]
    assert cached['coverage_confirmed'] is False
    assert larger_cache(tmp_path, 42, 4, 60) is None
    old = time.time() - 120
    os.utime(path, (old, old))
    assert larger_cache(tmp_path, 42, 2, 60) is None
    assert larger_cache(tmp_path, 42, 2, 60, offline=True)['count'] == 2
    snapshot['scope'] = 'wb_page_pool'
    path.write_text(json.dumps(snapshot), encoding='utf-8')
    assert larger_cache(tmp_path, 42, 2, 60) is None


def test_network_only_enriches_corroborated_dom_ids():
    async def scenario():
        events = []
        cfg = SimpleNamespace(wb_reviews_url='https://feedbacks1.wb.ru/feedbacks/v1/{pool}', max_response_bytes=100000)
        observer = NetworkObserver(cfg, lambda event, **fields: events.append((event, fields)))

        class Response:
            status = 200
            url = 'https://feedbacks1.wb.ru/feedbacks/v1/42'
            request = SimpleNamespace(resource_type='xhr')
            headers: ClassVar[dict[str, str]] = {'content-type': 'application/json'}

            async def body(self):
                return json.dumps({'feedbacks': [{'id': 'r1', 'nmId': 42, 'createdDate': '2026-01-01T10:00:00Z',
                    'productValuation': 5, 'text': 'review', 'photoLinks': ['a']},
                    {'id': 'r2', 'nmId': 42, 'createdDate': '2026-01-01T10:00:00Z',
                    'productValuation': 5, 'text': 'review', 'photoLinks': ['a']}]}).encode()

        observer.observe(Response())
        await asyncio.gather(*observer.tasks)
        rows = [row(), row(), row('different')]
        observer.enrich(rows, ['r1', None, 'r2'])
        assert len(rows) == 3 and rows[0]['has_photo'] is True and 'published_at' in rows[0]
        assert rows[1]['has_photo'] is False and rows[2]['has_photo'] is False
        assert observer.enriched == 1
        await observer.close()
        assert events[-1][0] == 'wb_network_summary'

    asyncio.run(scenario())


@pytest.mark.skipif(os.environ.get('REVIEWLENS_STAGE19_BROWSER_TEST') != '1', reason='Opt-in local Chromium fixture test')
def test_real_chromium_incremental_dom_and_adaptive_wait():
    from playwright.async_api import async_playwright

    async def scenario():
        async with async_playwright() as pw:
            kwargs = {'executable_path': os.environ['REVIEWLENS_STAGE19_CHROMIUM']} if os.environ.get('REVIEWLENS_STAGE19_CHROMIUM') else {}
            browser = await pw.chromium.launch(headless=True, **kwargs)
            try:
                page = await browser.new_page()
                await page.set_content('''<div class="feedbacksColorsItem--x isAll--x isActive--x">Все</div>
                  <div data-testid="feedbacks-list-item" data-feedback-id="r1"><span class="stars-line star5"></span>
                    <span class="itemDateWrapper--x">1 декабря</span><p itemprop="reviewBody">same <button>ещё</button></p></div>''')
                collector = IncrementalRows()
                rows, _, info = await collector.read(page)
                assert rows[0]['text'] == 'same' and rows[0]['has_photo'] is False
                assert info['changed_cards'] == 1
                _, _, info = await collector.read(page)
                assert info['changed_cards'] == 0
                await page.evaluate('''() => {const e=document.querySelector('[data-feedback-id="r1"]');
                    e.insertAdjacentHTML('beforeend','<div class="mediaGallery--x"><i data-testid="feedbacks-list-photo-viewer-trigger"></i></div>');
                    setTimeout(()=>{ const c=e.cloneNode(true); c.setAttribute('data-feedback-id','r2'); document.body.appendChild(c); }, 100); }''')
                _, _, wait_ms = await scroll_wait(page, {'step_pixels': 800, 'interval_seconds': 1.5}, 1, 0.1)
                assert wait_ms < 2000
                rows, _, info = await collector.read(page)
                assert len(rows) == 2 and all(r['has_photo'] for r in rows)
                assert rows[0]['text'] == rows[1]['text'] == 'same'
                assert info['changed_cards'] == 2
                _, _, info = await collector.read(page)
                assert info['changed_cards'] == 0
            finally:
                await browser.close()

    asyncio.run(scenario())
