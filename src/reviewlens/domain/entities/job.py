from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import (
    AnalysisProfile,
    CacheMode,
    CardSort,
    InputType,
    Marketplace,
    ReviewSort,
)
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import JobLimits, utc_now


@dataclass(frozen=True, slots=True)
class JobSpec:
    marketplaces: tuple[Marketplace, ...]
    input_type: InputType
    input_value: str
    card_limit: int
    review_limit: int
    min_reviews: int
    card_sort: CardSort
    review_sort: ReviewSort
    analysis_profile: AnalysisProfile
    cache_mode: CacheMode

    def validate(self, limits: JobLimits) -> None:
        if not self.marketplaces or len(set(self.marketplaces)) != len(self.marketplaces):
            raise DomainError("Select distinct marketplaces")
        if not self.input_value.strip():
            raise DomainError("Input cannot be empty")
        if self.input_type != InputType.QUERY and len(self.marketplaces) != 1:
            raise DomainError("A URL requires exactly one marketplace")
        if not 1 <= self.card_limit <= limits.max_cards:
            raise DomainError("Invalid card_limit")
        if not 1 <= self.min_reviews <= self.review_limit <= limits.max_reviews:
            raise DomainError("Invalid review limits")


@dataclass(frozen=True, slots=True)
class Job:
    spec: JobSpec
    settings_snapshot: str
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
