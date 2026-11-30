from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import AnalysisProfile
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import utc_now


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    snapshot_id: UUID
    analysis_key: str
    algorithm_version: str
    analysis_config_hash: str
    analysis_profile: AnalysisProfile
    score: float | None
    confidence: float
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.score is not None and not 0 <= self.score <= 100:
            raise DomainError("Score must be between 0 and 100")
        if not 0 <= self.confidence <= 1:
            raise DomainError("Confidence must be between 0 and 1")
