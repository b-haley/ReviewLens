"""Offline tests for DOM pool observations."""

import json
from html import escape

from reviewlens.marketplaces.live.dom_pool import (
    merge_prefix,
    parse_ozon,
    parse_wb,
)


def test_wb_all_preserves_identical_reviews():
    item = """
    <li data-testid="feedbacks-list-item">
        <span class="stars-line star5"></span>
        <p itemprop="reviewBody">РћРґРёРЅР°РєРѕРІС‹Р№ С‚РµРєСЃС‚ РѕС‚Р·С‹РІР°</p>
    </li>
    """

    html = (
        '<div class="feedbacksColorsItem--a '
        'isAll--b isActive--c">Р’СЃРµ</div>'
        + item
        + item
    )

    rows, scope, _ = parse_wb(html, 42)

    assert scope == "wb_all"
    assert len(rows) == 2
    assert rows[0]["text"] == rows[1]["text"]
    assert "review_id" not in rows[0]
    assert "review_sku" not in rows[0]
    assert "author_key" not in rows[0]


def test_append_only_collection():
    first = [{"rating": 5, "text": "same"}]
    second = first + first

    assert merge_prefix(first, second) == second
    assert merge_prefix(second, first) is None


def test_ozon_pinned_review_excluded():
    state = {
        "reviewHeader": {"rating": {"value": 5}},
        "reviewBody": {"content": [{"text": "Pinned"}]},
        "reviewFooter": {},
    }

    encoded = escape(json.dumps(state), quote=True)

    html = (
        '<div id="comments"></div>'
        '<div data-widget="pinnedReview">Pinned</div>'
        '<div id="state-pinnedReview-123-default-1" '
        f'data-state="{encoded}"></div>'
    )

    rows, _, info = parse_ozon(html, 42)

    assert rows == []
    assert info["pinned_excluded"] == 1

# ReviewLens stage 10.7
