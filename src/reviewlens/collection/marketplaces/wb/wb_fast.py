"""Incremental observations of ordinary WB review pages (no replay)."""

import asyncio
import json
import re
import time
from urllib.parse import urlsplit

from pydantic import ValidationError

from reviewlens.collection.marketplaces.wb.contracts import ContractError, wb_reviews

ITEM = '[data-testid="feedbacks-list-item"]'
# Only known review attachment CDNs, not product images or challenge resources.
MEDIA_URL = re.compile(r'^https://(?:feedback-\d+\.wbbasket\.ru|mow-feedback-uuid-\d+-cdn-\d+\.geobasket\.ru)/', re.IGNORECASE)

READ_JS = r'''() => {
    const selector = '[data-testid="feedbacks-list-item"]';
    const all = '[class*="feedbacksColorsItem--"][class*="isAll--"]';
    const key = '__reviewlensWB19';
    const text = (node) => {
        if (!node) return null;
        const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        const parts = [];
        while (walker.nextNode()) {
            const s = walker.currentNode.textContent.trim();
            if (s) parts.push(s);
        }
        return parts.join(' ') || null;
    };
    const parse = (node) => {
        const q = (s) => node.querySelector(s);
        const qa = (s) => Array.from(node.querySelectorAll(s));
        const ratings = new Set(qa('.stars-line').flatMap(el => Array.from(el.classList))
            .filter(c => /^star[1-5]$/.test(c)).map(c => Number(c.slice(4))));
        const bodies = qa('[itemprop="reviewBody"]').map(el => {
            const clone = el.cloneNode(true);
            clone.querySelectorAll('[data-feedback-text-trailing], button, [class*="updated--"]').forEach(x => x.remove());
            return text(clone);
        }).filter(Boolean);
        const params = qa('[class*="paramsItem--"]').filter(el => !el.querySelector('[class*="colorText--"]'))
            .map(text).filter(v => v && v !== '·');
        const tags = qa('[class*="content--"] [class*="container--"]').flatMap(el => {
            const label = text(el.querySelector('[class*="title--"]'));
            return ['Плюсы товара', 'Минусы товара'].includes(label)
                ? [{label, values: Array.from(el.querySelectorAll('li')).map(text).map(v => v || '')}] : [];
        });
        const gallery = q('[class*="mediaGallery--"]');
        let photo = null;
        if (q('[data-testid="feedbacks-list-photo-viewer-trigger"], [data-testid="feedback-media-swiper-photo"], [class*="mediaGallery--"] [class*="photo--"] img, [class*="mediaGallery--"] img[alt="photo preview"], [data-testid*="feedback-photo"], [data-testid*="review-photo"], [class*="photoList--"] img, [class*="photosList--"] img, [class*="photoItem--"] img, [class*="photoWrapper--"] img')) photo = true;
        else if ((!gallery || (gallery.querySelector('[class*="video--"], [data-testid*="video-viewer"]') && !gallery.querySelector('img:not([alt="video preview"])'))) && q('.stars-line') && q('[class*="itemDateWrapper--"]')) photo = false;
        return {rating: ratings.size === 1 ? [...ratings][0] : null,
                text: bodies.join('\n') || null, has_photo: photo,
                date_display: text(q('[class*="itemDateWrapper--"]')),
                color_display: text(q('[class*="colorText--"]')),
                variant_params_display: params, tags,
                observed_id: node.getAttribute('data-feedback-id') || node.getAttribute('data-review-id') || null};
    };
    if (!window[key]) {
        const state = {nodes: [], dirty: new Set(), cache: new WeakMap(), version: 0};
        const mark = (node) => {
            const el = node.nodeType === 1 ? node : node.parentElement;
            const item = el && el.closest(selector);
            if (item) state.dirty.add(item);
        };
        state.observer = new MutationObserver(records => {
            for (const r of records) {
                mark(r.target);
                for (const el of r.addedNodes) mark(el);
            }
            state.version++;
        });
        state.observer.observe(document.documentElement, {subtree:true, childList:true, characterData:true, attributes:true,
            attributeFilter:['class','data-testid','data-feedback-id','data-review-id','alt','itemprop','data-feedback-text-trailing']});
        window[key] = state;
    }
    const state = window[key];
    const nodes = Array.from(document.querySelectorAll(selector));
    const updates = [];
    for (let i = 0; i < nodes.length; i++) {
        const node = nodes[i];
        if (state.nodes[i] !== node || state.dirty.has(node) || !state.cache.has(node)) {
            const row = parse(node);
            state.cache.set(node, row);
            updates.push([i, row]);
        }
    }
    state.nodes = nodes;
    state.dirty.clear();
    const filters = Array.from(document.querySelectorAll(all));
    return {count:nodes.length, updates, filter_count: filters.length,
        active: filters.some(el => Array.from(el.classList).some(c => c.includes('isActive--')))};
}'''

STOP_JS = "() => { const s = window.__reviewlensWB19; if (s) { s.observer.disconnect(); delete window.__reviewlensWB19; } }"
SCROLL_JS = "(pixels) => { const nodes = document.querySelectorAll('[data-testid=\"feedbacks-list-item\"]'); if (nodes.length) nodes[nodes.length-1].scrollIntoView({block:'end',behavior:'instant'}); window.scrollBy(0,pixels); return window.scrollY; }"
GROWTH_JS = "n => document.querySelectorAll('[data-testid=\"feedbacks-list-item\"]').length > n"


class IncrementalRows:
    def __init__(self, *, require_all=True):
        self.require_all = require_all
        self.slots = []
        self.count = 0
        self.ids = []
        self.parsed = 0

    def apply(self, packet):
        count = packet['count']
        if packet['filter_count'] > 1 or (self.require_all and packet['filter_count'] and not packet['active']):
            raise ContractError('WB: invalid review filter')
        if count < len(self.slots):
            raise ContractError('WB: rendered list shrank; scope cannot be confirmed')
        self.slots.extend([None] * (count - len(self.slots)))
        for index, row in packet['updates']:
            if not 0 <= index < count:
                raise ContractError('WB: invalid DOM index')
            old = self.slots[index]
            if old and old.get('observed_id') and row.get('observed_id') and old['observed_id'] != row['observed_id']:
                raise ContractError('WB: review identity changed')
            self.slots[index] = row
            self.parsed += 1
        if any(row is None for row in self.slots):
            raise ContractError('WB: missing incremental rows')
        self.count = count
        valid = [row for row in self.slots if row.get('rating') is not None or row.get('text')]
        self.ids = [row.get('observed_id') for row in valid]
        rows = [{k: v for k, v in row.items() if k != 'observed_id'} for row in valid]
        scope = 'wb_variant' if not self.require_all else 'wb_all' if packet['active'] else 'wb_page_pool'
        return rows, scope, {
            'visible_cards': count, 'all_filter_active': packet['active'],
            'parsed_cards': self.parsed, 'changed_cards': len(packet['updates']),
        }

    async def read(self, page):
        return self.apply(await page.evaluate(READ_JS))


def challenge_visible_title(title):
    title = title.casefold()
    return 'captcha' in title or 'проверка безопасности' in title or 'antibot challenge' in title


async def scroll_wait(page, cfg, count, minimum_interval):
    from playwright.async_api import TimeoutError as PlaywrightTimeout

    start = time.perf_counter()
    position = await page.evaluate(SCROLL_JS, cfg['step_pixels'])
    scroll_ms = round((time.perf_counter() - start) * 1000)
    wait_start = time.perf_counter()
    try:
        handle = await page.wait_for_function(GROWTH_JS, arg=count, polling=150,
                                              timeout=1000 * max(2.0, minimum_interval, min(cfg['interval_seconds'], 5.0)))
        await handle.dispose()
    except PlaywrightTimeout:
        pass
    # Do not scroll faster than the configured source pacing.
    remaining = minimum_interval - (time.perf_counter() - start)
    if remaining > 0:
        await asyncio.sleep(remaining)
    return position, scroll_ms, round((time.perf_counter() - wait_start) * 1000)


async def skip_attachment(route):
    if route.request.resource_type in ('image', 'media') and MEDIA_URL.match(route.request.url):
        await route.abort()
    else:
        await route.continue_()


class NetworkObserver:
    """Only a known contract, from ordinary responses; no active network calls."""

    def __init__(self, cfg, trace):
        url = urlsplit(cfg.wb_reviews_url)
        self.host = url.netloc
        self.path = re.compile(re.escape(url.path).replace(re.escape('{pool}'), r'\d+') + '$')
        self.limit = cfg.max_response_bytes
        self.trace = trace
        self.tasks = set()
        self.reviews = {}
        self.conflicts = set()
        self.accepted = 0
        self.observed = 0
        self.enriched = 0

    def is_candidate(self, response):
        url = urlsplit(response.url)
        host = url.hostname or ''
        known = url.netloc == self.host and self.path.fullmatch(url.path)
        official = (host in ('wildberries.ru', 'wb.ru') or host.endswith(('.wildberries.ru', '.wb.ru')))
        review_path = re.search(r'/(?:feedbacks?|reviews?)(?:/|$)', url.path, re.IGNORECASE)
        return (url.scheme == 'https' and not url.username and not url.password
                and response.request.resource_type in ('xhr', 'fetch')
                and bool(known or (official and review_path)))

    def observe(self, response):
        if (not self.is_candidate(response) or response.status != 200
                or 'json' not in response.headers.get('content-type', '').lower()):
            return
        self.observed += 1
        if len(self.tasks) >= 2 or self.observed > 100:
            return
        task = asyncio.create_task(self._read(response))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _read(self, response):
        from playwright.async_api import Error as PlaywrightError

        try:
            length = response.headers.get('content-length')
            if length and int(length) > self.limit:
                return
            raw = await asyncio.wait_for(response.body(), timeout=3)
            if len(raw) > self.limit:
                return
            data = json.loads(raw)
            if not isinstance(data, dict):
                return
            page = wb_reviews(data)
            for review in page.reviews:
                if len(self.reviews) >= 20000:
                    break
                old = self.reviews.get(review.id)
                if old is not None and old != review:
                    self.conflicts.add(review.id)
                self.reviews[review.id] = review
            self.accepted += 1
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, ContractError, ValidationError, TimeoutError, PlaywrightError):
            return

    def enrich(self, rows, ids):
        # Never introduce unseen rows, or deduplicate by review text.
        for row, rid in zip(rows, ids, strict=False):
            review = self.reviews.get(rid)
            if review is None or rid in self.conflicts or review.rating != row.get('rating'):
                continue
            if ' '.join((review.text or '').split()) != ' '.join((row.get('text') or '').split()):
                continue
            row['published_at'] = review.published_at.isoformat()
            if review.photo_count is not None and (review.photo_count > 0 or row.get('has_photo') is None):
                row['has_photo'] = review.photo_count > 0
            self.enriched += 1

    async def close(self):
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.trace('wb_network_summary', observed=self.observed, accepted=self.accepted,
                   recognized_reviews=len(self.reviews), enriched=self.enriched)


def larger_cache(root, sku, limit, ttl, offline=False):
    """A fresh prefix of a larger confirmed-scope snapshot, never a cross-run union."""
    folder = root / 'var' / 'cache' / 'dom-pools'
    candidates = []
    for path in folder.glob(f'v1-wb-{sku}-*.json'):
        try:
            if not offline and time.time() - path.stat().st_mtime > ttl:
                continue
            snapshot = json.loads(path.read_text(encoding='utf-8'))
            if (snapshot.get('schema_version') != 1 or snapshot.get('observation_version') != 4
                    or snapshot.get('marketplace') != 'wb' or snapshot.get('page_sku') != sku
                    or snapshot.get('scope') != 'wb_all' or snapshot.get('sort_policy') != 'page_default'
                    or snapshot.get('stop_reason') not in ('requested_limit', 'no_growth')):
                continue
            reviews = snapshot.get('reviews')
            if not isinstance(reviews, list) or len(reviews) != snapshot.get('count') or len(reviews) < limit:
                continue
            candidates.append((path.stat().st_mtime, snapshot))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    if not candidates:
        return None
    _, snapshot = max(candidates, key=lambda pair: pair[0])
    return {**snapshot, 'reviews': snapshot['reviews'][:limit], 'count': limit,
            'stop_reason': 'requested_limit', 'coverage_confirmed': False}
