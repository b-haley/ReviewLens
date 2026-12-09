"""Bounded in-memory queue; mutations belong to one owning thread/event loop."""

from dataclasses import dataclass, replace
from threading import Event
from uuid import UUID, uuid4

from reviewlens.application.dto import AnalysisRequest, DesktopResult
from reviewlens.config.hashing import build_effective_config_hash
from reviewlens.config.schemas import Settings
from reviewlens.domain.entities.run import Run
from reviewlens.domain.enums import RunStatus


class Cancelled(RuntimeError):
    """Cooperative cancellation at a pipeline checkpoint."""


class CancellationToken:
    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def checkpoint(self) -> None:
        if self.cancelled:
            raise Cancelled


TERMINAL = frozenset({RunStatus.COMPLETED, RunStatus.PARTIAL, RunStatus.CANCELLED, RunStatus.FAILED})


@dataclass(frozen=True, slots=True)
class Task:
    request: AnalysisRequest
    settings: Settings
    run: Run
    result: DesktopResult | None = None
    message: str = ""


class TaskQueue:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("Queue capacity must be positive")
        self.capacity = capacity
        self._tasks: dict[UUID, Task] = {}
        self.active_id: UUID | None = None
        self.token: CancellationToken | None = None

    @property
    def tasks(self) -> tuple[Task, ...]:
        return tuple(self._tasks.values())

    @property
    def has_capacity(self) -> bool:
        """Terminal tasks remain in history but never consume a queue slot."""
        outstanding = sum(task.run.status not in TERMINAL for task in self._tasks.values())
        return outstanding < self.capacity

    def get(self, task_id: UUID) -> Task:
        return self._tasks[task_id]

    def _insert(self, request: AnalysisRequest, settings: Settings, job_id: UUID,
                attempt: int) -> Task:
        if not self.has_capacity:
            raise ValueError("Queue is full")
        captured = settings.model_copy(deep=True)
        run = Run(job_id, attempt, captured.app.algorithm_version,
                  build_effective_config_hash(captured))
        task = Task(request, captured, run)
        self._tasks[run.id] = task
        return task

    def submit(self, request: AnalysisRequest, settings: Settings) -> Task:
        return self._insert(request, settings, uuid4(), 1)

    def retry(self, task_id: UUID) -> Task:
        old = self.get(task_id)
        if old.run.status not in TERMINAL:
            raise ValueError("Only finished tasks can be repeated")
        attempt = max(t.run.attempt_number for t in self.tasks
                      if t.run.job_id == old.run.job_id) + 1
        return self._insert(old.request, old.settings, old.run.job_id, attempt)

    def _update(self, task: Task) -> Task:
        self._tasks[task.run.id] = task
        return task

    def start_next(self) -> tuple[Task, CancellationToken] | None:
        if self.active_id is not None:
            return None
        for task in self.tasks:
            if task.run.status == RunStatus.PENDING:
                task = self._update(replace(task, run=task.run.transition(RunStatus.RUNNING)))
                self.active_id = task.run.id
                self.token = CancellationToken()
                return task, self.token
        return None

    def cancel(self, task_id: UUID) -> None:
        task = self.get(task_id)
        if task.run.status == RunStatus.PENDING:
            self._update(replace(task, run=task.run.transition(RunStatus.CANCELLED)))
        elif task.run.status == RunStatus.RUNNING and self.token is not None:
            self.token.cancel()
            self._update(replace(task, run=task.run.transition(RunStatus.CANCELLING)))

    def finish(self, task_id: UUID, *, result: DesktopResult | None = None,
               error: str = "") -> Task:
        if task_id != self.active_id:
            raise ValueError("Not the active task")
        task = self.get(task_id)
        if task.run.status == RunStatus.CANCELLING:
            status = RunStatus.CANCELLED
            result, error = None, ""
        elif result is not None and not error:
            status = RunStatus.PARTIAL if result.partial else RunStatus.COMPLETED
        else:
            status = RunStatus.FAILED
            result, error = None, error or "MissingResult"
        task = self._update(replace(task, run=task.run.transition(status),
                                    result=result, message=error))
        self.active_id, self.token = None, None
        return task

    def clear_finished(self) -> None:
        self._tasks = {key: task for key, task in self._tasks.items()
                       if task.run.status not in TERMINAL}
