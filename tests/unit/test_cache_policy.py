from datetime import timedelta

from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import CacheDecision, CachePolicy, Coverage
from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import utc_now


def test_cache_coverage_and_ttl() -> None:
    now = utc_now()
    ttl = timedelta(hours=24)
    fresh = Coverage(now, 50, False, True)
    old = Coverage(now - ttl, 50, False, True)
    exhausted = Coverage(now, 1, True, True)
    partial = Coverage(now, 50, False, False)
    cases = [
        (CacheMode.AUTO, fresh, 50, CacheDecision.HIT),
        (CacheMode.AUTO, fresh, 51, CacheDecision.EXTEND),
        (CacheMode.AUTO, old, 20, CacheDecision.REFRESH),
        (CacheMode.AUTO, exhausted, 50, CacheDecision.HIT),
        (CacheMode.AUTO, partial, 20, CacheDecision.EXTEND),
        (CacheMode.AUTO, None, 20, CacheDecision.MISS),
        (CacheMode.REFRESH, fresh, 20, CacheDecision.REFRESH),
        (CacheMode.OFFLINE, old, 20, CacheDecision.STALE),
        (CacheMode.OFFLINE, partial, 20, CacheDecision.OFFLINE_MISS),
    ]
    for mode, state, limit, expected in cases:
        assert CachePolicy.evaluate(mode, state, limit=limit, ttl=ttl, now=now) == expected


def test_cache_key_sort_separation() -> None:
    assert build_coverage_key({"scope": "1", "sort": "newest"}) == build_coverage_key(
        {"sort": "newest", "scope": "1"},
    )
    assert build_coverage_key({"scope": "1", "sort": "newest"}) != build_coverage_key(
        {"scope": "1", "sort": "oldest"},
    )
