"""Direct submissions against fake, stored presentations; no provider calls."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import func, select

from app.db.models import AnswerSubmissionRow, ChapterRow
from app.db.repositories import SeanceSegment
from app.domain.answers.presentations import PendingPresentation
from tests.conftest import CHAPTER_ID, COURSE_ID, http_client, sign_in, sse_frames
from tests.fixtures.fake_llm import FakeLLM


def _presentation(client, *, status="material", key="number 374", mode="parcours", binding=None):
    app, repos = client.app, client.app.state.repos
    with repos.chapters._factory() as s:
        chapter = s.get(ChapterRow, CHAPTER_ID)
        language = repos.courses.get_owned(client.user["id"], COURSE_ID).language
        label = {"de": "Schlüssel", "en": "Key", "fr": "Clé", "nl": "Sleutel"}[language]
        chapter.pack = chapter.pack.replace("#### 6.1.2", f"**{label}:** {key}\n\n#### 6.1.2", 1)
        section = chapter.curriculum["sections"][0]["id"]
        version = chapter.content_version
        s.commit()
    ident = "a" * 32
    pending = PendingPresentation(ident, COURSE_ID, CHAPTER_ID, section, version,
                                  binding or {"exercise": "6.1.1"}, status)
    card = {"kind": "tool", "name": "display_board", "arguments": {"card": {
        "kind": "exercise", "title": "T", "statement": "S", "exercise_id": ident, "status": status}}}
    if mode == "parcours":
        repos.conversations.store_seance(client.user["id"], CHAPTER_ID, version, live_id=None,
            expected_count=0, segments=[SeanceSegment(section, [card], 1)], presentations=[pending])
    else:
        run = repos.conversations.start_revision(client.user["id"], COURSE_ID,
                                                  [{"chapter_id": CHAPTER_ID, "content_version": version}])
        repos.conversations.append(run.id, [card], expected_count=0, max_entries=400, max_chars=200000,
                                   presentations=[pending])
    return ident


def _body(ident, answer="374", request_id="request-1", source="card"):
    return {"exercise_id": ident, "answer": answer, "source": source, "request_id": request_id}


def _count(client):
    with client.app.state.repos.chapters._factory() as s:
        return s.scalar(select(func.count()).select_from(AnswerSubmissionRow))


async def test_material_submission_is_idempotent_and_stored_once(make_client, caplog):
    client, _ = make_client(FakeLLM([]), language="de", locale="de")
    async with client:
        ident = _presentation(client)
        with caplog.at_level("INFO"):
            first = await client.post("/api/answers", json=_body(ident))
            again = await client.post("/api/answers", json=_body(ident))
        assert first.status_code == 200 and first.json() == again.json()
        assert first.json()["verdict"] == "correct" and first.json()["basis"] == "material"
        assert _count(client) == 1
        live = client.app.state.repos.conversations.live(client.user["id"], CHAPTER_ID, mode="parcours")
        assert live.entries[-1]["kind"] == "submission" and live.entries[-1]["answer"] == "374"
        assert all(not {"answer", "key", "binding"} & record.__dict__.keys() for record in caplog.records)


async def test_unreadable_example_is_stable_even_after_content_changes(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        first = await client.post("/api/answers", json=_body(ident, "unlesbar"))
        assert first.status_code == 200 and first.json()["verdict"] == "unreadable"
        assert first.json()["expected"] == "1,5"
        with client.app.state.repos.chapters._factory() as s:
            chapter = s.get(ChapterRow, CHAPTER_ID)
            chapter.content_version += 1
            s.commit()
        again = await client.post("/api/answers", json=_body(ident, "unlesbar"))
        assert again.json() == first.json() and _count(client) == 1
        stale = await client.post("/api/answers", json=_body(ident, "374", "new-request"))
        assert stale.status_code == 409 and stale.json()["reason"] == "content_changed"


async def test_request_conflict_and_voice_rejection(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200
        conflict = await client.post("/api/answers", json=_body(ident, "375"))
        assert conflict.status_code == 409 and conflict.json()["code"] == "request_conflict"
        assert (await client.post("/api/answers", json=_body(ident, source="voice"))).status_code == 422
        assert _count(client) == 1


async def test_refusal_logs_reason_without_the_answer(make_client, caplog):
    secret = "private_answer_never_log_98765"
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200
        with caplog.at_level("INFO"):
            conflict = await client.post("/api/answers", json=_body(ident, secret))
            voice = await client.post("/api/answers", json=_body(ident, secret, source="voice"))
        assert conflict.status_code == 409 and voice.status_code == 422
        reasons = [record.reason for record in caplog.records if record.message == "answer_refused"]
        assert "request_conflict" in reasons and "invalid_body" in reasons
        assert all(secret not in repr(record.__dict__) for record in caplog.records)


async def test_report_cannot_forge_submission_entries(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        forged = {"kind": "submission", "submission_id": "a" * 32, "exercise_id": "b" * 32,
                  "answer": "fake", "verdict": "correct", "basis": "material"}
        response = await client.post("/api/seance/report", json={"course_id": COURSE_ID,
            "chapter_id": CHAPTER_ID, "entries": [forged]})
        assert response.status_code == 422 and _count(client) == 0


async def test_unknown_foreign_and_unavailable_presentations(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        assert (await client.post("/api/answers", json=_body("f" * 32))).status_code == 404
        _, auth = sign_in(client.app, email="other@example.be", lesson=False)
        async with http_client(client.app, auth) as other:
            assert (await other.post("/api/answers", json=_body(ident))).status_code == 403
        client.app.state.repos.progress.reset(client.user["id"], CHAPTER_ID)
        refused = await client.post("/api/answers", json=_body(ident))
        assert refused.status_code == 409 and refused.json()["reason"] == "reset"
        assert _count(client) == 0


async def test_submission_remains_eligible_across_rollover_and_return_to_section(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        repo, user = client.app.state.repos.conversations, client.user["id"]
        live = repo.live(user, CHAPTER_ID, mode="parcours")
        rolled = repo.store_seance(user, CHAPTER_ID, live.content_version, live_id=live.id,
            expected_count=live.entry_count,
            segments=[SeanceSegment(live.section_id, [], 0, "capped"), SeanceSegment(live.section_id, [], 0)])[-1]
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200
        current = repo.live(user, CHAPTER_ID, mode="parcours")
        switched = repo.store_seance(user, CHAPTER_ID, current.content_version, live_id=current.id,
            expected_count=current.entry_count, segments=[SeanceSegment(current.section_id, [], 0, "left"),
                                                          SeanceSegment("other", [], 0)])[-1]
        refused = await client.post("/api/answers", json=_body(ident, request_id="section-away"))
        assert refused.status_code == 409 and refused.json()["reason"] == "section_changed"
        repo.store_seance(user, CHAPTER_ID, live.content_version, live_id=switched.id, expected_count=0,
            segments=[SeanceSegment("other", [], 0, "left"), SeanceSegment(rolled.section_id, [], 0)])
        assert (await client.post("/api/answers", json=_body(ident, request_id="section-return"))).status_code == 200


async def test_closed_revision_refuses_new_submission(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client, mode="revision")
        repo = client.app.state.repos.conversations
        revision = repo.live_revision(client.user["id"], COURSE_ID)
        repo.close(revision.id, "capped")
        refused = await client.post("/api/answers", json=_body(ident))
        assert refused.status_code == 409 and refused.json()["reason"] == "revision_closed"
        assert _count(client) == 0


@pytest.mark.parametrize("status,key,answer,basis", [
    ("agrees", "number 374 | eval 374 at x = 0", "374", "both"),
    ("material", "choice B of A B C", "B", "material"),
])
async def test_material_agreement_and_choice_bases(make_client, status, key, answer, basis):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        if key.startswith("choice"):
            with client.app.state.repos.chapters._factory() as s:
                chapter = s.get(ChapterRow, CHAPTER_ID)
                chapter.pack = chapter.pack.replace(
                    "#### 6.1.1\n", "#### 6.1.1\n(A) Rot, (B) Blau, (C) Grün.\n", 1
                )
                s.commit()
        ident = _presentation(client, status=status, key=key)
        result = await client.post("/api/answers", json=_body(ident, answer, source="choice" if key.startswith("choice") else "card"))
        assert result.status_code == 200 and result.json()["verdict"] == "correct"
        assert result.json()["basis"] == basis


async def test_computed_variant_is_recomputed_from_the_binding(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    binding = {"task": {"evaluate": "2*x", "variable": "x", "at": "3"},
               "kind": "number", "rule": {"mode": "exact", "round": None}}
    async with client:
        ident = _presentation(client, status="computed", binding=binding)
        result = await client.post("/api/answers", json=_body(ident, "6"))
        assert result.status_code == 200 and result.json()["verdict"] == "correct"
        assert result.json()["basis"] == "computed"


async def test_changed_key_status_is_unavailable(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client, status="agrees", key="number 374 | eval 373 at x = 0")
        result = await client.post("/api/answers", json=_body(ident))
        assert result.status_code == 409 and result.json()["reason"] == "key_unavailable"
        assert _count(client) == 0


async def test_checker_exception_is_undecided_without_logging_content(make_client, monkeypatch, caplog):
    from app.services import answers as module

    secret = "private_answer_and_key_98765"
    def broken(*args, **kwargs):
        raise RuntimeError(secret)
    monkeypatch.setattr(module, "check", broken)
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        with caplog.at_level("INFO"):
            result = await client.post("/api/answers", json=_body(ident, secret))
        assert result.status_code == 200 and result.json()["verdict"] == "undecided"
        assert result.json()["reason"] == "checker_error"
        assert any(record.message == "check_failed" for record in caplog.records)
        assert all(secret not in repr(record.__dict__) for record in caplog.records)


async def test_storage_error_does_not_expose_or_log_sql_parameters(make_client, monkeypatch, caplog):
    from sqlalchemy.exc import SQLAlchemyError

    secret = "private_database_parameters_98765"
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        def broken(*args, **kwargs):
            raise SQLAlchemyError(secret)
        monkeypatch.setattr(client.app.state.repos.conversations, "store_submission", broken)
        with caplog.at_level("INFO"):
            result = await client.post("/api/answers", json=_body(ident, secret))
        assert result.status_code == 500 and secret not in result.text
        assert all(secret not in repr(record.__dict__) for record in caplog.records)
        assert any(record.message == "answer_refused" and record.reason == "storage" for record in caplog.records)


@pytest.mark.parametrize("mode", ["parcours", "revision"])
async def test_simultaneous_identical_requests_are_idempotent(make_client, mode):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client, mode=mode)
        one, two = await asyncio.gather(client.post("/api/answers", json=_body(ident)),
                                        client.post("/api/answers", json=_body(ident)))
        assert one.status_code == two.status_code == 200 and one.json() == two.json()
        assert _count(client) == 1
        from app.db.models import ExerciseResultRow
        with client.app.state.repos.chapters._factory() as session:
            assert session.scalar(select(func.count()).select_from(ExerciseResultRow)) == (1 if mode == "revision" else 0)


async def test_concurrent_distinct_attempts_use_optimistic_guard_and_can_retry(make_client, monkeypatch):
    import threading
    from app.services import answers as module

    barrier = threading.Barrier(2)
    real_check = module.check
    def simultaneous(*args, **kwargs):
        result = real_check(*args, **kwargs)
        barrier.wait(timeout=5)
        return result

    monkeypatch.setattr(module, "check", simultaneous)
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        first_body, second_body = _body(ident, request_id="r1"), _body(ident, request_id="r2")
        one, two = await asyncio.gather(client.post("/api/answers", json=first_body),
                                        client.post("/api/answers", json=second_body))
        assert sorted((one.status_code, two.status_code)) == [200, 409]
        failed = one if one.status_code == 409 else two
        assert failed.json()["code"] == "conversation_busy" and _count(client) == 1
        monkeypatch.setattr(module, "check", real_check)
        retry = await client.post("/api/answers", json=first_body if one.status_code == 409 else second_body)
        assert retry.status_code == 200 and _count(client) == 2


async def test_concurrent_conflicting_reuse_of_request_id_is_refused(make_client, monkeypatch):
    import threading
    from app.services import answers as module

    barrier = threading.Barrier(2)
    real_check = module.check
    def simultaneous(*args, **kwargs):
        result = real_check(*args, **kwargs)
        barrier.wait(timeout=5)
        return result

    monkeypatch.setattr(module, "check", simultaneous)
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        one, two = await asyncio.gather(client.post("/api/answers", json=_body(ident, "374")),
                                        client.post("/api/answers", json=_body(ident, "375")))
        assert sorted((one.status_code, two.status_code)) == [200, 409]
        conflict = one if one.status_code == 409 else two
        assert conflict.json()["code"] == "request_conflict" and _count(client) == 1


@pytest.mark.parametrize("mode", ["parcours", "revision"])
async def test_active_turn_refuses_submission_until_it_finishes(make_client, mode):
    from app.providers.base import Completed

    class HoldingLLM:
        model = "fake"

        def __init__(self):
            self.started, self.resume = asyncio.Event(), asyncio.Event()

        @asynccontextmanager
        async def stream(self, **kwargs):
            async def events():
                self.started.set()
                await self.resume.wait()
                yield Completed()
            yield events()

    llm = HoldingLLM()
    client, _ = make_client(llm, language="de")
    async with client:
        ident = _presentation(client, mode=mode)
        if mode == "parcours":
            url, payload = "/api/chat", {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID, "message": "Hello"}
        else:
            revision = client.app.state.repos.conversations.live_revision(client.user["id"], COURSE_ID)
            url, payload = "/api/revision/turn", {"course_id": COURSE_ID, "revision_id": revision.id, "message": "Hello"}
        turn = asyncio.create_task(client.post(url, json=payload))
        await asyncio.wait_for(llm.started.wait(), timeout=10)
        busy = await client.post("/api/answers", json=_body(ident))
        assert busy.status_code == 409 and busy.json()["code"] == "conversation_busy"
        assert _count(client) == 0
        llm.resume.set()
        assert (await asyncio.wait_for(turn, timeout=10)).status_code == 200
        retry = await client.post("/api/answers", json=_body(ident))
        assert retry.status_code == 200 and retry.json()["verdict"] == "correct"


@pytest.mark.parametrize("mode", ["parcours", "revision"])
async def test_submission_is_readable_and_allows_a_message_less_tutor_turn(make_client, mode):
    from app.providers.base import Completed, TextDelta

    llm = FakeLLM([[TextDelta("Weiter."), Completed()]])
    client, _ = make_client(llm, language="de", locale="en")
    async with client:
        ident = _presentation(client, mode=mode)
        answer = await client.post("/api/answers", json=_body(ident))
        assert answer.status_code == 200
        if mode == "parcours":
            read = (await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance")).json()
            entries = read["seance"]["entries"]
            notebook = (await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/notebook")).json()
            assert any(item["kind"] == "submission" and item["answer"] == "374"
                       for section in notebook["sections"] for item in section["items"])
            assert any(item["kind"] == "card" and item["card"].get("exercise_id") == ident
                       for section in notebook["sections"] for item in section["items"])
            url, payload = "/api/chat", {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID, "message": None}
        else:
            revision = client.app.state.repos.conversations.live_revision(client.user["id"], COURSE_ID)
            read = (await client.get(f"/api/courses/{COURSE_ID}/revision")).json()
            entries = read["revision"]["entries"]
            url, payload = "/api/revision/turn", {"course_id": COURSE_ID, "revision_id": revision.id, "message": None}
        assert entries[-1]["kind"] == "submission" and entries[-1]["answer"] == "374"
        turn = await client.post(url, json=payload)
        assert turn.status_code == 200
        assert next(data for name, data in sse_frames(turn.text) if name == "turn.stored")["message_id"] is None
        rendered = [item["content"] for item in llm.calls[0]["input"] if item.get("role") == "user"]
        assert "Antwort zu 6.1.1: „374“ — Prüfer: richtig; Grundlage: Lösung im Material." in rendered
        # Repeating a message-less turn after the tutor answered is rejected.
        assert (await client.post(url, json=payload)).status_code == 422


async def test_fake_provider_bound_card_submit_and_next_german_turn(make_client):
    from app.providers.base import Completed, TextDelta
    from tests.conftest import LESSON, sse_frames, tool_call

    card = {"kind": "exercise", "title": "Aufgabe", "statement": "Erfunden",
            "check": {"exercise": "6.1.1"}}
    llm = FakeLLM([[tool_call("start_section", {"section_id": "folgen"}, "start"),
                    tool_call("display_board", {"card": card}, "board"), Completed()],
                   [Completed()], [TextDelta("Weiter."), Completed()]])
    client, _ = make_client(llm, language="de", locale="de")
    async with client:
        with client.app.state.repos.chapters._factory() as s:
            chapter = s.get(ChapterRow, CHAPTER_ID)
            chapter.pack = chapter.pack.replace("#### 6.1.2", "**Schlüssel:** number 374\n\n#### 6.1.2", 1)
            s.commit()
        initial = await client.post("/api/chat", json={**LESSON, "message": None})
        events = sse_frames(initial.text)
        ids = next(data["exercise_ids"] for name, data in events if name == "turn.stored")
        assert len(ids) == 1
        first = await client.post("/api/answers", json=_body(ids[0]))
        again = await client.post("/api/answers", json=_body(ids[0]))
        assert first.json() == again.json() and first.json()["verdict"] == "correct"
        assert first.json()["basis"] == "material" and _count(client) == 1
        next_turn = await client.post("/api/chat", json={**LESSON, "message": None})
        assert next_turn.status_code == 200
        rendered = [item["content"] for item in llm.calls[-1]["input"] if item.get("role") == "user"]
        assert "Antwort zu 6.1.1: „374“ — Prüfer: richtig; Grundlage: Lösung im Material." in rendered


async def test_failed_tutor_turn_preserves_submission_and_can_retry(make_client):
    from app.providers.base import Completed, Failed, TextDelta

    llm = FakeLLM([[Failed(code="provider_unavailable", message="failure")], [TextDelta("Weiter."), Completed()]])
    client, _ = make_client(llm, language="de", discussion_max_entries=2)
    async with client:
        ident = _presentation(client)
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200
        payload = {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID, "message": None}
        failed = await client.post("/api/chat", json=payload)
        assert "event: error" in failed.text
        live = client.app.state.repos.conversations.live(client.user["id"], CHAPTER_ID, mode="parcours")
        assert live.entries[-1]["kind"] == "submission" and _count(client) == 1
        retry = await client.post("/api/chat", json=payload)
        assert "event: turn.stored" in retry.text
        rendered = [item["content"] for item in llm.calls[-1]["input"] if item.get("role") == "user"]
        assert any("Antwort zu 6.1.1" in text for text in rendered)


async def test_full_revision_waits_for_the_tutor_reply_to_a_submission(make_client):
    from app.providers.base import Completed, Failed, TextDelta

    llm = FakeLLM([[Failed(code="provider_unavailable", message="failure")], [TextDelta("Weiter."), Completed()]])
    client, _ = make_client(llm, language="de", discussion_max_entries=2)
    async with client:
        ident = _presentation(client, mode="revision")
        repo = client.app.state.repos.conversations
        revision = repo.live_revision(client.user["id"], COURSE_ID)
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200
        assert repo.live_revision(client.user["id"], COURSE_ID).entries[-1]["kind"] == "submission"
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200  # idempotent retry
        extra = await client.post("/api/answers", json=_body(ident, request_id="another"))
        assert extra.status_code == 409 and extra.json()["reason"] == "revision_full"
        payload = {"course_id": COURSE_ID, "revision_id": revision.id, "message": None}
        assert (await client.post("/api/revision/turn", json={**payload, "message": "more"})).status_code == 409
        failed = await client.post("/api/revision/turn", json=payload)
        assert failed.status_code == 200 and "event: error" in failed.text
        assert repo.live_revision(client.user["id"], COURSE_ID) is not None
        reply = await client.post("/api/revision/turn", json=payload)
        assert reply.status_code == 200 and "event: turn.stored" in reply.text
        rendered = [item["content"] for item in llm.calls[-1]["input"] if item.get("role") == "user"]
        assert any("Antwort zu 6.1.1" in text and "374" in text for text in rendered)
        closed = repo.get_revision(client.user["id"], COURSE_ID, revision.id)
        assert not closed.live and closed.closed_reason == "capped"


@pytest.mark.parametrize("operation", ["report", "next_turn", "revision_turn"])
async def test_stopped_turn_guard_is_waited_out(make_client, operation):
    from app.providers.base import Completed, TextDelta

    llm = FakeLLM([[TextDelta("Weiter."), Completed()]])
    client, _ = make_client(llm, language="de")
    async with client:
        mode = "revision" if operation == "revision_turn" else "parcours"
        _presentation(client, mode=mode)
        repo, user = client.app.state.repos.conversations, client.user["id"]
        live = repo.live_revision(user, COURSE_ID) if mode == "revision" else repo.live(user, CHAPTER_ID, mode=mode)
        token = repo.acquire_turn(user, live.id, live.entry_count)
        if operation == "report":
            url = "/api/seance/report"
            payload = {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID,
                       "entries": [{"kind": "learner", "text": "Gestoppt"}]}
        elif operation == "next_turn":
            url, payload = "/api/chat", {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID, "message": "Weiter"}
        else:
            url, payload = "/api/revision/turn", {"course_id": COURSE_ID, "revision_id": live.id, "message": "Weiter"}
        request = asyncio.create_task(client.post(url, json=payload))
        await asyncio.sleep(0.15)
        assert not request.done()
        await asyncio.to_thread(repo.release_turn, live.id, token)
        result = await asyncio.wait_for(request, timeout=5)
        assert result.status_code == (204 if operation == "report" else 200)
        saved = repo.get_revision(user, COURSE_ID, live.id) if mode == "revision" else repo.live(user, CHAPTER_ID, mode=mode)
        assert any(entry.get("text") == ("Gestoppt" if operation == "report" else "Weiter") for entry in saved.entries)


async def test_report_logs_busy_only_if_retries_are_exhausted(make_client, monkeypatch, caplog):
    from app.api import turn_wait

    monkeypatch.setattr(turn_wait, "WAIT_SECONDS", 0.12)
    monkeypatch.setattr(turn_wait, "POLL_SECONDS", 0.01)
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        _presentation(client)
        repo, user = client.app.state.repos.conversations, client.user["id"]
        live = repo.live(user, CHAPTER_ID, mode="parcours")
        token = repo.acquire_turn(user, live.id, live.entry_count)
        payload = {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID,
                   "entries": [{"kind": "learner", "text": "private"}]}
        with caplog.at_level("WARNING"):
            failed = await client.post("/api/seance/report", json=payload)
        assert failed.status_code == 409
        records = [record for record in caplog.records if record.message == "seance_store_failed"]
        assert len(records) == 1 and "private" not in repr(records[0].__dict__)
        caplog.clear()
        request = asyncio.create_task(client.post("/api/seance/report", json=payload))
        await asyncio.sleep(0.04)
        await asyncio.to_thread(repo.release_turn, live.id, token)
        assert (await request).status_code == 204
        assert not [record for record in caplog.records if record.message == "seance_store_failed"]


async def test_changed_content_during_check_never_stores_submission(make_client, monkeypatch):
    from app.services import answers as module
    real_check = module.check
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client)
        def change_then_check(*args, **kwargs):
            checked = real_check(*args, **kwargs)
            with client.app.state.repos.chapters._factory() as s:
                chapter = s.get(ChapterRow, CHAPTER_ID)
                chapter.content_version += 1
                s.commit()
            return checked
        monkeypatch.setattr(module, "check", change_then_check)
        result = await client.post("/api/answers", json=_body(ident))
        assert result.status_code == 409 and result.json()["reason"] == "content_changed"
        assert _count(client) == 0


async def test_required_unit_reason_survives_retry_and_seance_read(make_client):
    client, _ = make_client(FakeLLM([]), language="de", locale="de")
    async with client:
        ident = _presentation(client, key="number 4 g form unit")
        first = await client.post("/api/answers", json=_body(ident, "4000 mg"))
        assert first.status_code == 200
        assert first.json()["verdict"] == "form_differs" and first.json()["reason"] == "required_unit"
        again = await client.post("/api/answers", json=_body(ident, "4000 mg"))
        assert again.json() == first.json()
        live = client.app.state.repos.conversations.live(client.user["id"], CHAPTER_ID, mode="parcours")
        assert live.entries[-1]["reason"] == "required_unit"
        correct = await client.post("/api/answers", json=_body(ident, "4 g", "second-request"))
        assert correct.json()["verdict"] == "correct" and "reason" not in correct.json()


async def test_revision_submission_records_once_without_changing_self_assessments(make_client):
    from app.db.models import ExerciseResultRow, RevisionResultRow
    from app.db.base import utcnow
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client, mode="revision")
        with client.app.state.repos.chapters._factory() as session:
            session.add(RevisionResultRow(user_id=client.user["id"], course_id=COURSE_ID, chapter_id=CHAPTER_ID,
                section_id="suites", outcome="shaky", content_version=1, created_at=utcnow()))
            session.commit()
        first = await client.post("/api/answers", json=_body(ident))
        retry = await client.post("/api/answers", json=_body(ident))
        assert first.status_code == 200 and retry.json() == first.json()
        with client.app.state.repos.chapters._factory() as session:
            rows = list(session.scalars(select(ExerciseResultRow)))
            assert len(rows) == 1 and rows[0].submission_id == first.json()["submission_id"]
            assert (rows[0].chapter_id, rows[0].exercise_ref, rows[0].verdict) == (CHAPTER_ID, "6.1.1", "correct")
            assert [row.outcome for row in session.scalars(select(RevisionResultRow))] == ["shaky"]


async def test_revision_checked_view_and_review_label_endpoint(make_client):
    client, _ = make_client(FakeLLM([]), language="de", locale="de")
    async with client:
        ident = _presentation(client, mode="revision")
        assert (await client.post("/api/answers", json=_body(ident))).status_code == 200
        url = f"/api/courses/{COURSE_ID}/revision"
        payload = {"chapter_id": CHAPTER_ID, "exercise": "6.1.1 b)", "review": True}
        assert (await client.put(f"{url}/labels", json=payload)).status_code == 204
        view = (await client.get(url)).json()
        assert len(view["checked"]) == 1 and view["checked"][0]["review"] is True
        assert view["checked"][0]["review_source"] == "student"
        assert not {"answer", "key", "expected"} & view["checked"][0].keys()
        assert (await client.put(f"{url}/labels", json={**payload, "review": None})).status_code == 204
        assert (await client.get(url)).json()["checked"][0]["review"] is False
        assert (await client.put(f"{url}/labels", json={**payload, "exercise": "6.9.9"})).status_code == 422
        assert (await client.put(f"{url}/labels", json={**payload, "exercise": "Berechne x"})).status_code == 422
        assert (await client.put(f"{url}/labels", json={**payload, "chapter_id": "f" * 32})).status_code == 404
        repos = client.app.state.repos
        other = repos.users.create("other-label@example.test", "Other", "hash")
        foreign_course = repos.courses.create(other.id, "Other", "mathematics", max_courses=30)
        foreign_chapter = repos.chapters.create(foreign_course.id, "source", max_chapters=40)
        assert (await client.put(f"{url}/labels", json={**payload, "chapter_id": foreign_chapter.id})).status_code == 404
        assert (await client.put(f"/api/courses/{foreign_course.id}/revision/labels", json=payload)).status_code == 404


async def test_unitless_computed_answer_compares_value_before_extra_unit(make_client):
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        task = {"kind": "number", "solve": None, "evaluate": "3750", "at": "1", "variable": "x", "round": None}
        binding = {"task": task, "kind": "number", "rule": {"mode": "exact", "round": None}}
        ident = _presentation(client, status="computed", binding=binding)
        wrong = await client.post("/api/answers", json=_body(ident, "1 m", "wrong"))
        matching = await client.post("/api/answers", json=_body(ident, "3750 m", "matching"))
        assert wrong.status_code == matching.status_code == 200
        assert wrong.json()["verdict"] == "incorrect" and wrong.json()["basis"] == "computed"
        assert matching.json()["verdict"] == "unit_differs" and matching.json()["basis"] == "computed"


@pytest.mark.parametrize("mode", ["parcours", "revision"])
async def test_chat_proposal_streams_and_stores_with_learner_message(make_client, mode):
    from app.providers.base import Completed
    from tests.conftest import tool_call

    llm = FakeLLM([[tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()]])
    client, _ = make_client(llm)
    async with client:
        ident = _presentation(client, mode=mode)
        if mode == "parcours":
            url = "/api/chat"
            payload = {"course_id": COURSE_ID, "chapter_id": CHAPTER_ID, "message": "Je pense 374"}
            read_url = f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance"
            read_key = "seance"
        else:
            revision = client.app.state.repos.conversations.live_revision(client.user["id"], COURSE_ID)
            url = "/api/revision/turn"
            payload = {"course_id": COURSE_ID, "revision_id": revision.id, "message": "Je pense 374"}
            read_url = f"/api/courses/{COURSE_ID}/revision"
            read_key = "revision"
        response = await client.post(url, json=payload)
        events = sse_frames(response.text)
        proposal = next(data for name, data in events if name == "answer.proposed")
        stored = next(data for name, data in events if name == "turn.stored")
        assert proposal["exercise_id"] == ident and proposal["answer"] == "374"
        assert proposal["message_id"] == stored["message_id"]
        entries = (await client.get(read_url)).json()[read_key]["entries"]
        assert next(e for e in entries if e.get("name") == "propose_answer")["message_id"] == stored["message_id"]


@pytest.mark.parametrize("mode", ["parcours", "revision"])
async def test_chat_submission_is_checked_stored_and_idempotent(make_client, mode, caplog):
    from app.db.models import ExerciseResultRow
    client, _ = make_client(FakeLLM([]), language="de")
    async with client:
        ident = _presentation(client, mode=mode)
        body = {**_body(ident, source="chat"), "message_id": "learner-message"}
        with caplog.at_level("INFO"):
            first = await client.post("/api/answers", json=body)
            retry = await client.post("/api/answers", json=body)
        assert first.status_code == 200 and first.json()["verdict"] == "correct"
        assert retry.json() == first.json() and _count(client) == 1
        conflict = await client.post("/api/answers", json={**body, "message_id": "another"})
        assert conflict.status_code == 409 and conflict.json()["code"] == "request_conflict"
        repos = client.app.state.repos
        live = (repos.conversations.live(client.user["id"], CHAPTER_ID, mode="parcours") if mode == "parcours"
                else repos.conversations.live_revision(client.user["id"], COURSE_ID))
        assert live.entries[-1]["message_id"] == "learner-message"
        with repos.chapters._factory() as session:
            row = session.scalar(select(AnswerSubmissionRow))
            assert row.source == "chat" and row.message_id == "learner-message"
            assert session.scalar(select(func.count()).select_from(ExerciseResultRow)) == (mode == "revision")
        assert all(not {"answer", "key", "binding"} & record.__dict__.keys() for record in caplog.records)


@pytest.mark.parametrize("body", [
    {"source": "chat"}, {"source": "chat", "message_id": None},
    {"source": "chat", "message_id": ""}, {"source": "chat", "message_id": "x" * 65},
    {"source": "card", "message_id": "m"}, {"source": "choice", "message_id": "m"},
    {"source": "card", "message_id": None}, {"source": "voice", "message_id": "m"},
])
async def test_chat_message_id_contract(make_client, body):
    client, _ = make_client(FakeLLM([]))
    async with client:
        ident = _presentation(client)
        assert (await client.post("/api/answers", json={**_body(ident), **body})).status_code == 422
        assert _count(client) == 0


async def test_chat_submission_refuses_ineligible_presentation(make_client):
    client, _ = make_client(FakeLLM([]))
    async with client:
        ident = _presentation(client)
        with client.app.state.repos.chapters._factory() as session:
            chapter = session.get(ChapterRow, CHAPTER_ID)
            chapter.content_version += 1
            session.commit()
        response = await client.post("/api/answers", json={**_body(ident, source="chat"), "message_id": "m"})
        assert response.status_code == 409 and response.json()["code"] == "exercise_unavailable"
        assert _count(client) == 0
