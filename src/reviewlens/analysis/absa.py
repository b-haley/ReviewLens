"""Use the local ABSA worker without importing ML dependencies into ReviewLens."""

import asyncio
import json
import os
import re
import subprocess
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Thread

_VERSION = re.compile(r"wb-absa-(?:[a-z0-9]+-)*v[1-9][0-9]*")
_POLARITY = ("positive", "negative", "mixed", "neutral")
_ASPECT = (*_POLARITY, "not_mentioned")
_CLASSES = {
    "sentiment": _POLARITY, "contains_negative": (True, False),
    "quality": _ASPECT, "delivery": _ASPECT, "packaging": _ASPECT,
    "size": ("fits", "runs_small", "runs_large", "mixed", "neutral", "not_mentioned"),
    "completeness": ("complete", "incomplete", "wrong", "mixed", "neutral", "not_mentioned"),
}
_BATCH_SIZE = 16
_CACHE_SIZE = 2048
_WORKER_ERRORS = (OSError, ValueError, TypeError, KeyError, NotImplementedError)


class AbsaUnavailable(Exception):
    """The configured model cannot provide results for this card."""


@dataclass(frozen=True, slots=True)
class Prediction:
    labels: dict[str, str | bool]
    uncertain: frozenset[str]
    truncated: bool


def _prediction(row: dict) -> Prediction:
    labels, uncertain, truncated = row["labels"], row["uncertain"], row["truncated"]
    if (not isinstance(labels, dict) or labels.keys() != _CLASSES.keys()
            or type(labels["contains_negative"]) is not bool
            or any(labels[head] not in values for head, values in _CLASSES.items())
            or not isinstance(uncertain, list)
            or any(not isinstance(head, str) or head not in _CLASSES for head in uncertain)
            or type(truncated) is not bool):
        raise ValueError("invalid review prediction")
    return Prediction(labels, frozenset(uncertain), truncated)


async def _stop_worker(process):
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    await process.wait()


async def _start_worker(executable, bundle, root):
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = await asyncio.create_subprocess_exec(
        str(executable), "-m", "ml.desktop_worker", str(bundle), cwd=root,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, creationflags=flags,
    )
    try:
        ready = await asyncio.wait_for(process.stdout.readline(), timeout=90)
        if json.loads(ready) != {"ready": bundle.name}:
            raise ValueError("unexpected worker version")
    except (_WORKER_ERRORS + (asyncio.CancelledError,)):
        await _stop_worker(process)
        raise
    return process


async def _predict_batches(process, pending, progress):
    results = {}
    for start in range(0, len(pending), _BATCH_SIZE):
        batch = pending[start:start + _BATCH_SIZE]
        progress(f"Анализ текста отзывов: {start}/{len(pending)}…")
        async with asyncio.timeout(45):
            process.stdin.write(json.dumps(batch).encode("ascii") + b"\n")
            await process.stdin.drain()
            rows = json.loads(await process.stdout.readline())
        if not isinstance(rows, list) or len(rows) != len(batch):
            raise ValueError("incomplete ABSA batch")
        results.update((text, _prediction(row)) for text, row in zip(batch, rows, strict=True))
    return results


class AbsaRuntime:
    """Keep the offline model process on one event loop for the lifetime of the app."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._loop_ready = Future()
        self._process = None
        self._bundle = None
        self._thread = Thread(target=self._serve, name="ReviewLens ABSA", daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            asyncio.run(self._run())
        except Exception as exc:  # noqa: BLE001 -- thread boundary: propagate startup failures to the waiting caller
            if not self._loop_ready.done():
                self._loop_ready.set_exception(exc)

    async def _run(self):
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()
        warmup = asyncio.create_task(self._warmup())
        self._loop_ready.set_result(asyncio.get_running_loop())
        try:
            await self._stop.wait()
        finally:
            warmup.cancel()
            await asyncio.gather(warmup, return_exceptions=True)
            async with self._lock:
                await self._discard()

    async def _warmup(self):
        service = AbsaService(self.root)
        if service.version is not None:
            with suppress(*_WORKER_ERRORS):
                async with self._lock:
                    await self._worker(*service.worker_paths(), progress=lambda _: None)

    async def _discard(self):
        if self._process is not None:
            process, self._process = self._process, None
            await _stop_worker(process)

    async def _worker(self, executable, bundle, progress):
        if self._bundle != bundle or self._process is None or self._process.returncode is not None:
            await self._discard()
            progress("Загрузка модели анализа отзывов…")
            self._process = await _start_worker(executable, bundle, self.root)
            self._bundle = bundle
        return self._process

    async def predict(self, executable, bundle, pending, progress):
        loop = await asyncio.shield(asyncio.wrap_future(self._loop_ready))
        future = asyncio.run_coroutine_threadsafe(self._predict(executable, bundle, pending, progress), loop)
        return await asyncio.wrap_future(future)

    async def _predict(self, executable, bundle, pending, progress):
        async with self._lock:
            process = await self._worker(executable, bundle, progress)
            try:
                return await _predict_batches(process, pending, progress)
            except (_WORKER_ERRORS + (asyncio.CancelledError,)):
                # If a response was interrupted, start with a clean pipe next time.
                await self._discard()
                raise

    @property
    def is_ready(self):
        process = self._process
        return process is not None and process.returncode is None

    def close(self):
        try:
            loop = self._loop_ready.result()
            loop.call_soon_threadsafe(self._stop.set)
        finally:
            self._thread.join()


class AbsaService:
    """A model selection and bounded, in-memory cache for one analysis."""

    def __init__(self, root: Path, runtime: AbsaRuntime | None = None) -> None:
        self.root = root.resolve()
        self.runtime = runtime
        self.version = None
        self._cache: dict[str, Prediction] = {}
        try:
            config = json.loads((root / "config/absa.json").read_text(encoding="utf-8-sig"))
            version = config["model_version"]
            if isinstance(version, str) and _VERSION.fullmatch(version):
                self.version = version
        except (OSError, ValueError, TypeError, KeyError):
            pass

    async def predict(self, texts: Sequence[str], progress: Callable[[str], None]) -> list[Prediction]:
        if self.version is None:
            raise AbsaUnavailable("Проверьте настройку модели в config/absa.json.")
        pending = list(dict.fromkeys(text for text in texts if text not in self._cache))
        if not pending:
            return [self._cache[text] for text in texts]

        executable, bundle = self.worker_paths()
        try:
            run = self.runtime.predict if self.runtime is not None else self._predict_pending
            results = await run(executable, bundle, pending, progress)
        except _WORKER_ERRORS as exc:
            raise AbsaUnavailable("Проверьте комплект модели и окружение .venv-ml.") from exc
        predictions = [results[text] if text in results else self._cache[text] for text in texts]
        self._cache.update(results)
        excess = len(self._cache) - _CACHE_SIZE
        if excess > 0:
            for text in list(self._cache)[:excess]:
                del self._cache[text]
        return predictions

    def worker_paths(self):
        executable = ".venv-ml/Scripts/python.exe" if os.name == "nt" else ".venv-ml/bin/python"
        return self.root / executable, self.root / "data/models" / self.version

    async def _predict_pending(self, executable, bundle, pending, progress):
        progress("Загрузка модели анализа отзывов…")
        process = await _start_worker(executable, bundle, self.root)
        try:
            return await _predict_batches(process, pending, progress)
        finally:
            await _stop_worker(process)
