from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import require_aware


class CacheDecision(StrEnum):
    HIT = "hit"
    REFRESH = "refresh"
    EXTEND = "extend"
    MISS = "miss"
    OFFLINE_MISS = "offline_miss"
    STALE = "stale"


@dataclass(frozen=True, slots=True)
class Coverage:
    last_success_at: datetime | None
    covered_count: int
    exhausted: bool
    complete: bool

    def __post_init__(self) -> None:
        require_aware(self.last_success_at)
        if self.covered_count < 0 or (self.exhausted and not self.complete):
            raise ValueError("Invalid coverage")
        if self.complete and self.last_success_at is None:
            raise ValueError("Complete coverage requires a successful fetch")


class CachePolicy:
    @staticmethod
    def evaluate(mode: CacheMode, state: Coverage | None, *, limit: int,
                 ttl: timedelta, now: datetime) -> CacheDecision:
        require_aware(now)
        if limit < 1 or ttl <= timedelta(0):
            raise ValueError("Invalid cache limit or TTL")
        covered = state is not None and state.complete and (
            state.covered_count >= limit or state.exhausted
        )
        fresh = False
        if state is not None and state.last_success_at is not None:
            require_aware(state.last_success_at)
            fresh = timedelta(0) <= now - state.last_success_at < ttl
        if mode in (CacheMode.OFFLINE, CacheMode.REANALYZE):
            if not covered:
                return CacheDecision.OFFLINE_MISS
            return CacheDecision.HIT if fresh else CacheDecision.STALE
        if state is None:
            return CacheDecision.MISS
        if mode == CacheMode.REFRESH or not fresh:
            return CacheDecision.REFRESH
        return CacheDecision.HIT if covered else CacheDecision.EXTEND
