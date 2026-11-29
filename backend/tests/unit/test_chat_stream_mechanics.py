from __future__ import annotations

import types

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from app.api import sse as sse_module
from app.api.schemas.events import HEARTBEAT, TurnStart


class _Request:
    def __init__(self, disconnect_after: int = 999) -> None:
        self._checks = 0
        self._after = disconnect_after
        self.state = types.SimpleNamespace()  # what locale_of reads
        self.headers: dict[str, str] = {}

    async def is_disconnected(self) -> bool:
        self._checks += 1
        return self._checks >= self._after


class _SlowTutor:
    """One event, then a long silence, so the heartbeat has to fire."""

    def __init__(self, silence_s: float) -> None:
        self._silence = silence_s
        self.closed = False

    async def run_turn(self, items: list[Any], ctx: Any) -> AsyncIterator[Any]:
        try:
            yield TurnStart(turn_id="t")
            await asyncio.sleep(self._silence)
        finally:
            self.closed = True


async def _collect(tutor: Any, request: Any, limit: int) -> list[str]:
    out: list[str] = []
    agen = sse_module.stream_turn(tutor, [], None, request)
    try:
        async for frame in agen:
            out.append(frame)
            if len(out) >= limit:
                break
    finally:
        await agen.aclose()
    return out


async def test_heartbeat_on_an_idle_stream(monkeypatch) -> None:
    monkeypatch.setattr(sse_module, "HEARTBEAT_INTERVAL_S", 0.01)
    tutor = _SlowTutor(silence_s=5)
    frames = await _collect(tutor, _Request(), limit=3)
    assert frames[0].startswith("event: turn.start")
    assert frames[1] == HEARTBEAT
    assert frames[2] == HEARTBEAT


async def test_disconnect_stops_the_stream_and_closes_the_generator(monkeypatch) -> None:
    monkeypatch.setattr(sse_module, "HEARTBEAT_INTERVAL_S", 0.01)
    tutor = _SlowTutor(silence_s=5)
    # Already gone before the first event: nothing is sent, and the turn is closed.
    frames = [f async for f in sse_module.stream_turn(tutor, [], None, _Request(disconnect_after=1))]
    assert frames == []
    await asyncio.sleep(0)
    assert tutor.closed is True


async def test_disconnect_stops_driving_the_turn_between_events() -> None:
    """An abandoned turn must not keep calling the provider to the last round."""
    produced = 0

    class _Tutor:
        async def run_turn(self, items: list[Any], ctx: Any) -> AsyncIterator[Any]:
            nonlocal produced
            for _ in range(10):
                produced += 1
                yield TurnStart(turn_id="t")

    frames = [f async for f in sse_module.stream_turn(_Tutor(), [], None, _Request(disconnect_after=3))]
    assert len(frames) < 10
    assert produced < 10


async def test_generator_closed_exactly_once_on_normal_completion() -> None:
    closes = 0

    class _Tutor:
        async def run_turn(self, items: list[Any], ctx: Any) -> AsyncIterator[Any]:
            nonlocal closes
            try:
                yield TurnStart(turn_id="t")
            finally:
                closes += 1

    frames = [f async for f in sse_module.stream_turn(_Tutor(), [], None, _Request())]
    assert len(frames) == 1
    assert closes == 1


# --- the only store hook (spec 018 D7, amended) -------------------------------------------


class _Hooks:
    def __init__(self) -> None:
        self.completed: list[list[Any]] = []

    async def complete(self, produced: list[Any], end: Any) -> None:
        self.completed.append(list(produced))


def _stream(tutor: Any, request: Any, hooks: _Hooks):
    return sse_module.stream_turn(tutor, [], None, request, hooks.complete)


async def test_a_completed_turn_is_stored_once_with_what_it_produced() -> None:
    from app.api.schemas.events import TurnEnd

    class _Tutor:
        async def run_turn(self, items: list[Any], ctx: Any) -> AsyncIterator[Any]:
            yield TurnStart(turn_id="t")
            yield TurnEnd(reason="end")

    hooks = _Hooks()
    frames = [f async for f in _stream(_Tutor(), _Request(), hooks)]
    assert len(frames) == 2 and len(hooks.completed) == 1
    assert [type(e).__name__ for e in hooks.completed[0]] == ["TurnStart"]


async def test_turn_stored_is_sent_only_after_successful_store(caplog):
    from app.api.schemas.events import TurnEnd

    class Tutor:
        async def run_turn(self, items, ctx):
            yield TurnStart(turn_id="t")
            yield TurnEnd(reason="end")

    async def success(produced, end):
        return sse_module.StoredTurn(["a" * 32], None)

    with caplog.at_level("INFO"):
        frames = [f async for f in sse_module.stream_turn(Tutor(), [], None, _Request(), success)]
    assert [f.splitlines()[0] for f in frames] == ["event: turn.start", "event: turn.stored", "event: turn.end"]
    assert '"exercise_ids":["' + "a" * 32 + '"]' in frames[1]
    assert '"message_id":null' in frames[1]
    records = [record for record in caplog.records if record.message == "turn_stored"]
    assert len(records) == 1 and records[0].exercise_count == 1

    async def failure(produced, end):
        raise RuntimeError("store failed")

    frames = [f async for f in sse_module.stream_turn(Tutor(), [], None, _Request(), failure)]
    assert not any(frame.startswith("event: turn.stored") for frame in frames)
    assert frames[-1].startswith("event: turn.end")


async def test_failure_logs_stack_frames_without_exception_text(caplog):
    from app.api.schemas.events import TurnEnd
    from app.logging_config import JsonFormatter

    secret = "answer_key_material_secret"

    class FailingTutor:
        async def run_turn(self, items, ctx):
            yield TurnStart(turn_id="t")
            raise RuntimeError(secret)

    class CompletedTutor:
        async def run_turn(self, items, ctx):
            yield TurnEnd(reason="end")

    async def fail_store(produced, end):
        raise RuntimeError(secret)

    with caplog.at_level("ERROR"):
        [frame async for frame in sse_module.stream_turn(FailingTutor(), [], None, _Request())]
        [frame async for frame in sse_module.stream_turn(CompletedTutor(), [], None, _Request(), fail_store)]
    records = [record for record in caplog.records if record.message in {"turn_failed", "turn_complete_hook_failed"}]
    assert {record.message for record in records} == {"turn_failed", "turn_complete_hook_failed"}
    for record in records:
        assert record.traceback and all(set(frame) == {"file", "line", "function"} for frame in record.traceback)
        assert record.reason == "RuntimeError" and secret not in JsonFormatter().format(record)
        assert record.exc_info is None


async def test_a_failed_turn_stores_nothing() -> None:
    class _Tutor:
        async def run_turn(self, items: list[Any], ctx: Any) -> AsyncIterator[Any]:
            yield TurnStart(turn_id="t")
            raise RuntimeError("provider down")

    hooks = _Hooks()
    [f async for f in _stream(_Tutor(), _Request(), hooks)]
    assert hooks.completed == []


async def test_a_disconnect_between_events_stores_nothing() -> None:
    """The browser reports a turn the learner stopped itself; a dropped connection is a turn
    that never happened, which is what its `retry()` assumes."""

    class _Tutor:
        async def run_turn(self, items: list[Any], ctx: Any) -> AsyncIterator[Any]:
            for _ in range(10):
                yield TurnStart(turn_id="t")

    hooks = _Hooks()
    [f async for f in _stream(_Tutor(), _Request(disconnect_after=3), hooks)]
    assert hooks.completed == []


async def test_a_stream_closed_mid_turn_cancels_the_pump_and_stores_nothing(monkeypatch) -> None:
    """What a cancelled request does: the response stops iterating and closes the stream while
    the turn is still running. Nothing is left running behind it."""
    monkeypatch.setattr(sse_module, "HEARTBEAT_INTERVAL_S", 0.01)
    tutor = _SlowTutor(silence_s=5)
    hooks = _Hooks()
    agen = _stream(tutor, _Request(), hooks)
    first = await agen.__anext__()
    assert first.startswith("event: turn.start")
    await agen.aclose()
    assert tutor.closed is True
    assert hooks.completed == []
    assert not hasattr(sse_module, "settle") and not hasattr(sse_module, "_PENDING")


async def test_stream_renews_and_releases_turn_lease_on_disconnect(monkeypatch):
    monkeypatch.setattr(sse_module, "LEASE_RENEW_INTERVAL_S", 0.01)
    calls = []
    async def renew():
        calls.append("renew")
        return True
    async def release():
        calls.append("release")
    agen = sse_module.stream_turn(_SlowTutor(5), [], None, _Request(), on_close=release, renew_lease=renew)
    assert (await agen.__anext__()).startswith("event: turn.start")
    await asyncio.sleep(0.04)
    await agen.aclose()
    assert "renew" in calls and calls[-1] == "release"


async def test_disconnect_releases_guard_before_slow_provider_cleanup():
    cleanup_started, finish_cleanup, released = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class SlowCleanupTutor:
        async def run_turn(self, items, ctx):
            try:
                yield TurnStart(turn_id="t")
                await asyncio.sleep(60)
            finally:
                cleanup_started.set()
                await finish_cleanup.wait()

    async def release():
        released.set()

    stream = sse_module.stream_turn(SlowCleanupTutor(), [], None, _Request(), on_close=release)
    await stream.__anext__()
    closing = asyncio.create_task(stream.aclose())
    await asyncio.wait_for(cleanup_started.wait(), 1)
    await asyncio.wait_for(released.wait(), 1)
    assert not closing.done()
    finish_cleanup.set()
    await closing


async def test_release_survives_response_cancellation_during_disconnect():
    releasing, finish, released = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def release():
        releasing.set()
        await finish.wait()
        released.set()

    async def consume():
        return [frame async for frame in sse_module.stream_turn(
            _SlowTutor(5), [], None, _Request(disconnect_after=1), on_close=release)]

    response = asyncio.create_task(consume())
    await asyncio.wait_for(releasing.wait(), 1)
    response.cancel()
    await asyncio.sleep(0)
    finish.set()
    await asyncio.gather(response, return_exceptions=True)
    assert released.is_set()


async def test_wait_for_stopped_turn_is_bounded(monkeypatch):
    import pytest
    from app.api import turn_wait
    from app.domain.errors import ConversationBusy

    monkeypatch.setattr(turn_wait, "WAIT_SECONDS", 0.06)
    monkeypatch.setattr(turn_wait, "POLL_SECONDS", 0.01)
    attempts = 0

    def busy():
        nonlocal attempts
        attempts += 1
        raise ConversationBusy()

    with pytest.raises(ConversationBusy):
        await asyncio.wait_for(turn_wait.after_turn_released(busy), timeout=1)
    assert attempts > 1
