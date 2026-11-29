"""SSE framing for a tutor turn, shared by the two turn routes (007 design 3.9).

Once the first byte is out the status is already 200, so every later failure
becomes an in-stream error event rather than an HTTP code (001 design 5).

`on_complete` is how a turn stores what was said, in both modes: it runs after the
turn's last event and before `turn.end` reaches the browser, so a failure to store is
still an `error` event the learner sees, and a turn that ended badly — a provider
failure, a disconnect, a cancellation — never calls it at all (007 NFR 4.4.1). There
is no other hook, on purpose: a stream that ends early stores nothing, in any mode,
which is what the browser's `retry()` assumes. A parcours turn the learner stopped is
reported by the browser itself (`POST /api/seance/report`, spec 018 D7), and the
browser holds its next turn until that report is answered, so the order of the two
writes is the learner's.
"""

from __future__ import annotations

import asyncio
import logging
import traceback
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

import anyio
from fastapi import Request
from fastapi.responses import StreamingResponse

from app.api.locale import locale_of
from app.api.schemas.events import HEARTBEAT, SSE_HEADERS, ErrorEvent, TurnEnd, TurnEvent, TurnStored, to_sse
from app.domain.errors import ConversationBusy, TutorError
from app.domain.locale import Locale
from app.services.tools.context import TurnContext
from app.services.tutor_service import TutorService

log = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_S = 15.0
LEASE_RENEW_INTERVAL_S = 30.0

@dataclass(frozen=True)
class StoredTurn:
    exercise_ids: list[str]
    message_id: str | None


OnComplete = Callable[[list[TurnEvent], TurnEnd], Awaitable[StoredTurn | None]]


def turn_response(
    tutor: TutorService,
    items: list,
    ctx: TurnContext,
    request: Request,
    on_complete: OnComplete | None = None,
    on_close: Callable[[], Awaitable[None]] | None = None,
    renew_lease: Callable[[], Awaitable[bool]] | None = None,
) -> StreamingResponse:
    """One turn as an SSE response. The media type and the headers are part of the
    contract, so they live here rather than in each controller."""
    return StreamingResponse(
        stream_turn(tutor, items, ctx, request, on_complete, on_close, renew_lease),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


def _error_event(exc: TutorError, locale: Locale) -> ErrorEvent:
    """The `error` event of a turn that failed, in the language of the request."""
    return ErrorEvent(code=exc.code, message=exc.message(locale))


def _log_failure(event: str, exc: Exception) -> None:
    """Log stack frames only; exception text and source lines can contain material."""
    frames = [{"file": frame.filename, "line": frame.lineno, "function": frame.name}
              for frame in traceback.extract_tb(exc.__traceback__)]
    log.error(event, extra={"reason": type(exc).__name__, "traceback": frames})


async def stream_turn(
    tutor: TutorService,
    items: list,
    ctx: TurnContext,
    request: Request,
    on_complete: OnComplete | None = None,
    on_close: Callable[[], Awaitable[None]] | None = None,
    renew_lease: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    generator = tutor.run_turn(items, ctx)
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    locale = locale_of(request)
    lease_lost = asyncio.Event()
    release_task: asyncio.Task[None] | None = None

    async def release_guard() -> None:
        nonlocal release_task
        if on_close is None:
            return

        async def release() -> None:
            try:
                assert on_close is not None
                await on_close()
            except Exception as exc:
                _log_failure("turn_lease_release_failed", exc)

        if release_task is None:
            release_task = asyncio.create_task(release())
        # The pump can be cancelled while it is releasing; keep the one release
        # running and let the outer cleanup await that same operation.
        await asyncio.shield(release_task)

    async def maintain_lease() -> None:
        assert renew_lease is not None
        while True:
            await asyncio.sleep(LEASE_RENEW_INTERVAL_S)
            try:
                if not await renew_lease():
                    lease_lost.set()
                    return
            except Exception as exc:
                _log_failure("turn_lease_renew_failed", exc)
                lease_lost.set()
                return

    async def pump() -> None:
        # Only a turn that stores reads these back; one that stores nothing must not
        # pay to buffer a thousand deltas it would discard.
        produced: list[TurnEvent] = []
        try:
            async for event in generator:
                # Checked as each event is produced, so an abandoned turn stops
                # driving the provider instead of running to completion.
                if await request.is_disconnected():
                    await release_guard()
                    return
                if isinstance(event, TurnEnd) and on_complete is not None:
                    try:
                        if lease_lost.is_set():
                            raise ConversationBusy()
                        stored = await on_complete(produced, event)
                        if stored is not None:
                            log.info("turn_stored", extra={"user_id": ctx.user_id if ctx else None,
                                                           "exercise_count": len(stored.exercise_ids)})
                            await queue.put(to_sse(TurnStored(exercise_ids=stored.exercise_ids, message_id=stored.message_id)))
                    except TutorError as exc:
                        await queue.put(to_sse(_error_event(exc, locale)))
                    except Exception as exc:
                        _log_failure("turn_complete_hook_failed", exc)
                        await queue.put(to_sse(_error_event(TutorError(), locale)))
                if on_complete is not None:
                    produced.append(event)
                await queue.put(to_sse(event))
        except Exception as exc:
            if not isinstance(exc, TutorError):
                _log_failure("turn_failed", exc)
                exc = TutorError()
            await queue.put(to_sse(_error_event(exc, locale)))
            await queue.put(to_sse(TurnEnd(reason="end")))
        finally:
            await queue.put(None)

    task = asyncio.create_task(pump())
    renew_task = asyncio.create_task(maintain_lease()) if renew_lease is not None else None
    try:
        while True:
            try:
                frame = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_INTERVAL_S)
            except TimeoutError:
                if await request.is_disconnected():
                    break
                yield HEARTBEAT
                continue
            if frame is None:
                break
            yield frame
    finally:
        # Starlette cancels the response on disconnect. Shield cleanup from that
        # cancellation and release before waiting for a slow provider to wind down.
        with anyio.CancelScope(shield=True):
            task.cancel()
            if renew_task is not None:
                renew_task.cancel()
            await release_guard()
            await asyncio.gather(task, return_exceptions=True)
            if renew_task is not None:
                await asyncio.gather(renew_task, return_exceptions=True)
            await generator.aclose()
