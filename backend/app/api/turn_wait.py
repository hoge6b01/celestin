"""Give a stopped stream a short time to release its conversation guard."""
import asyncio
from collections.abc import Callable
from typing import TypeVar

from starlette.concurrency import run_in_threadpool

from app.domain.errors import ConversationBusy

T = TypeVar("T")
WAIT_SECONDS = 5.0
POLL_SECONDS = 0.05


async def after_turn_released(work: Callable[[], T]) -> T:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WAIT_SECONDS
    while True:
        try:
            return await run_in_threadpool(work)
        except ConversationBusy:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise
            await asyncio.sleep(min(POLL_SECONDS, remaining))
