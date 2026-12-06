import asyncio
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from reviewlens.analysis.statistical import extract_features
from reviewlens.marketplaces.live.dom_pool import merge_prefix
from reviewlens.marketplaces.live.observations import visible_photo
from reviewlens.marketplaces.live.wb_visible import parse_visible_html
from reviewlens.orchestration.async_cancel import run_cancellable
from reviewlens.orchestration.scheduler import CancellationToken, Cancelled


def test_wb_photo_attachments_are_counted_per_review():
    card = '<div data-testid="feedbacks-list-item"><span class="stars-line star5"></span><span class="itemDateWrapper--abc">1 декабря</span>{}</div>'
    photo = '<div class="container--TJJ2l mediaGallery--qY9Bp"><ul class="gallery--aFap6"><li class="photo--Dr3js" data-testid="feedbacks-list-photo-viewer-trigger"><img alt="photo preview" loading="lazy" data-src-pb="https://feedback-06.wbbasket.ru/example/ms.webp"></li></ul></div>'
    plain = '<p itemprop="reviewBody">Отзыв</p><img alt="avatar" src="avatar.webp">'
    rows = parse_visible_html(card.format(photo * 3) + card.format(plain), page_sku=123)['reviews']
    assert [row['has_photo'] for row in rows] == [True, False]
    assert rows[0]['text'] is None
    revisions = tuple(SimpleNamespace(text_lexical=row['text'], rating=row['rating'], has_photo=row['has_photo'], author_key=None) for row in rows)
    near = SimpleNamespace(min_informative_tokens=2, character_ngram=2, simhash_bits=32,
                           max_hamming_distance=2, jaccard_threshold=.8, min_cluster_size=2)
    cfg = SimpleNamespace(near_duplicates=near, short_text_max_tokens=2)
    evidence = {}
    features = extract_features(revisions, cfg, exhausted=False, burst_threshold=1, members=evidence)
    assert features['photo_ratio'].value == .5
    assert features['photo_ratio'].numerator == 1
    assert features['photo_ratio'].denominator == 2
    assert evidence['photo_ratio'] == revisions[:1]


def test_gallery_without_known_photo_is_not_a_photo():
    node = BeautifulSoup('<div class="mediaGallery--abc"><img src="poster.webp"></div>', 'html.parser')
    assert visible_photo(node) is None


def test_prefix_late_photo_upgrade_does_not_duplicate_reviews():
    old = [{'text': 'same', 'has_photo': False}]
    current = [{'text': 'same', 'has_photo': True}, {'text': 'same', 'has_photo': False}]
    assert merge_prefix(old, current) == current
    assert merge_prefix(current, [{'text': 'different'}, current[1]]) is None
    assert merge_prefix(current, [{'text': 'same', 'has_photo': None}, current[1]]) == current


def test_cancel_interrupts_await_and_waits_for_cleanup():
    async def scenario():
        token = CancellationToken()
        started = asyncio.Event()
        closed = asyncio.Event()

        async def operation():
            try:
                started.set()
                await asyncio.sleep(30)
            finally:
                await asyncio.sleep(0)
                closed.set()

        worker = asyncio.create_task(run_cancellable(operation(), token))
        await started.wait()
        token.cancel()
        with pytest.raises(Cancelled):
            await asyncio.wait_for(worker, timeout=2)
        assert closed.is_set()

    asyncio.run(scenario())


def test_cancellable_normal_result():
    async def scenario():
        return await run_cancellable(asyncio.sleep(0, result=42), CancellationToken())

    assert asyncio.run(scenario()) == 42
