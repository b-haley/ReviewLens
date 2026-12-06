"""Interrupt asynchronous worker operations and await their normal cleanup."""

import asyncio
from collections.abc import Coroutine
from contextlib import suppress
from typing import Any

from reviewlens.orchestration.scheduler import CancellationToken


async def run_cancellable[T](operation: Coroutine[Any, Any, T], token: CancellationToken) -> T:
    task = asyncio.create_task(operation)
    try:
        while not task.done():
            token.checkpoint()
            await asyncio.wait((task,), timeout=0.1)
        result = await task
        token.checkpoint()
        return result
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        elif not task.cancelled():
            task.exception()
