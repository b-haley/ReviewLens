from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import RunStatus
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import utc_now

_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.PENDING: frozenset({RunStatus.RUNNING, RunStatus.CANCELLED}),
    RunStatus.RUNNING: frozenset({RunStatus.COMPLETED, RunStatus.PARTIAL, RunStatus.FAILED,
                                 RunStatus.CANCELLING, RunStatus.INTERRUPTED}),
    RunStatus.CANCELLING: frozenset({RunStatus.CANCELLED, RunStatus.INTERRUPTED}),
}
_TERMINAL = frozenset(RunStatus) - frozenset(_TRANSITIONS)


@dataclass(frozen=True, slots=True)
class Run:
    job_id: UUID
    attempt_number: int
    algorithm_version: str
    effective_config_hash: str
    id: UUID = field(default_factory=uuid4)
    status: RunStatus = RunStatus.PENDING
    started_at: datetime | None = None
    finished_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.attempt_number < 1 or not self.algorithm_version or not self.effective_config_hash:
            raise DomainError("Invalid Run metadata")

    def transition(self, status: RunStatus) -> "Run":
        if status not in _TRANSITIONS.get(self.status, frozenset()):
            raise DomainError(f"Invalid Run transition: {self.status} -> {status}")
        now = utc_now()
        return replace(self, status=status,
                       started_at=now if status == RunStatus.RUNNING else self.started_at,
                       finished_at=now if status in _TERMINAL else self.finished_at)
