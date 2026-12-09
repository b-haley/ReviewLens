"""Single-owner async job executor, independent of Qt and HTTP frameworks."""
import asyncio
from dataclasses import dataclass
from uuid import UUID

from reviewlens.application.async_cancel import run_cancellable
from reviewlens.application.scheduler import TaskQueue
from reviewlens.application.serialization import public_data
from reviewlens.config.loader import load_settings


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    run_id: UUID
    sequence: int
    message: str


class JobService:
    """One event loop/owner. No durable distributed queue or user authorization yet."""
    def __init__(self, analysis, capacity=8):
        self.analysis = analysis
        self.queue = TaskQueue(capacity)
        self._events = {}
        self._execution = asyncio.Lock()

    def submit(self, request, settings=None):
        task = self.queue.submit(request, settings if settings is not None else load_settings(self.analysis.root))
        self._events[task.run.id] = []
        return task.run.id

    def cancel(self, run_id):
        self.queue.cancel(run_id)

    def status(self, run_id):
        task = self.queue.get(run_id)
        return public_data(task.run)

    def result(self, run_id):
        task = self.queue.get(run_id)
        return public_data(task.result) if task.result is not None else None

    def events(self, run_id, after=0):
        self.queue.get(run_id)
        return tuple(public_data(e) for e in self._events[run_id] if e.sequence > after)

    def clear_finished(self):
        self.queue.clear_finished()
        self._events = {task.run.id: self._events[task.run.id] for task in self.queue.tasks}

    async def run_next(self):
        async with self._execution:
            started = self.queue.start_next()
            if started is None:
                return None
            task, token = started
            run_id = task.run.id
            events = self._events[run_id]

            def progress(message):
                token.checkpoint()
                events.append(ProgressEvent(run_id, len(events)+1, str(message)))

            try:
                result = await run_cancellable(self.analysis.analyze(task.request, progress, settings=task.settings), token)
                self.queue.finish(run_id, result=result)
            except asyncio.CancelledError:
                self.queue.cancel(run_id)
                self.queue.finish(run_id, error="Cancelled")
                raise
            # Job boundary: record unexpected failures as terminal task state.
            except Exception as exc:  # noqa: BLE001
                self.queue.finish(run_id, error=type(exc).__name__)
            return run_id

    async def drain(self):
        while await self.run_next() is not None:
            pass
