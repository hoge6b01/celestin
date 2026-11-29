"""The fake-provider path from a bound board card to an eligible stored presentation."""
from app.db.models import ChapterRow
from app.providers.base import Completed
from tests.conftest import CHAPTER_ID, COURSE_ID, LESSON, seed_progress, sse_frames, tool_call
from tests.fixtures.fake_llm import FakeLLM


def _script():
    card = {"kind": "exercise", "title": "Exercice", "statement": "Inventé",
            "check": {"exercise": "6.1.1"}}
    return FakeLLM([[tool_call("start_section", {"section_id": "suites"}),
                     tool_call("display_board", {"card": card})], [Completed()]])


def _key_pack(app):
    with app.state.repos.chapters._factory() as session:
        chapter = session.get(ChapterRow, CHAPTER_ID)
        chapter.pack = chapter.pack.replace("#### 6.1.2", "**Clé:** number 59\n\n#### 6.1.2", 1)
        session.commit()


async def test_bound_parcours_turn_stores_presentation_and_restores_eligibility(make_client):
    client, _ = make_client(_script())
    async with client:
        _key_pack(client.app)
        response = await client.post("/api/chat", json={**LESSON, "message": None})
        events = sse_frames(response.text)
        board = next(data for name, data in events if name == "board.set")["card"]
        stored = next(data for name, data in events if name == "turn.stored")
        assert stored == {"exercise_ids": [board["exercise_id"]], "message_id": None}
        assert board["status"] == "material" and "Inventé" not in board["statement"]
        assert "**Réponse" not in board["statement"]
        response = await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance")
        cards = [e["arguments"]["card"] for e in response.json()["seance"]["entries"]
                 if e["name"] == "display_board"]
        assert cards[0]["exercise_id"] == board["exercise_id"] and cards[0]["eligible"] is True


async def test_review_uses_opened_section_instead_of_other_active_progress(make_client):
    client, _ = make_client(_script())
    async with client:
        _key_pack(client.app)
        seed_progress(client.app, client.user["id"], CHAPTER_ID, ["suites"], "sa-definition")
        response = await client.post("/api/chat", json={**LESSON, "message": None})
        events = sse_frames(response.text)
        board = next(data for name, data in events if name == "board.set")["card"]
        assert next(data for name, data in events if name == "turn.stored")["exercise_ids"] == [board["exercise_id"]]
        seance = (await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance")).json()["seance"]
        assert seance["section_id"] == "suites"
        assert next(e for e in seance["entries"] if e["name"] == "display_board")["arguments"]["card"]["eligible"] is True


async def test_failed_store_never_announces_presentation(make_client, monkeypatch, caplog):
    client, _ = make_client(_script())
    async with client:
        _key_pack(client.app)
        def fail(*args, **kwargs):
            raise RuntimeError("secret_answer_and_key_in_database_error")
        monkeypatch.setattr(client.app.state.repos.conversations, "store_seance", fail)
        response = await client.post("/api/chat", json={**LESSON, "message": None})
        names = [name for name, _ in sse_frames(response.text)]
        assert "board.set" in names and "error" in names and "turn.stored" not in names
        assert all("secret_answer_and_key_in_database_error" not in repr(record.__dict__)
                   for record in caplog.records)


async def test_missing_card_drops_presentation_without_losing_turn(make_client, monkeypatch, caplog):
    from app.api.routes import chat
    from app.api.schemas.chat import TutorEntry

    client, _ = make_client(_script())
    async with client:
        _key_pack(client.app)
        monkeypatch.setattr(chat, "entries_from_events", lambda events: [TutorEntry(kind="tutor", text="Saved")])
        with caplog.at_level("WARNING"):
            response = await client.post("/api/chat", json={**LESSON, "message": "Hello"})
        events = sse_frames(response.text)
        assert next(data for name, data in events if name == "turn.stored")["exercise_ids"] == []
        assert all(name != "error" for name, _ in events)
        assert any(record.message == "exercise_unbound" and record.reason == "missing_card"
                   for record in caplog.records)
        seance = (await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance")).json()["seance"]
        assert any(entry["kind"] == "learner" for entry in seance["entries"])
        assert any(entry["kind"] == "tutor" and entry["text"] == "Saved" for entry in seance["entries"])


async def test_revision_turn_binds_and_restores_card(make_client):
    card = {"kind": "exercise", "title": "Exercice", "statement": "Inventé",
            "check": {"exercise": "6.1.1"}}
    client, _ = make_client(FakeLLM([[tool_call("display_board", {"card": card})], [Completed()]]))
    async with client:
        _key_pack(client.app)
        url = f"/api/courses/{COURSE_ID}/revision"
        revision = (await client.post(url, json={"chapter_ids": [CHAPTER_ID]})).json()["revision"]
        response = await client.post("/api/revision/turn", json={"course_id": COURSE_ID,
            "revision_id": revision["id"], "message": None})
        events = sse_frames(response.text)
        board = next(data for name, data in events if name == "board.set")["card"]
        assert next(data for name, data in events if name == "turn.stored") == {"exercise_ids": [board["exercise_id"]], "message_id": None}
        entries = (await client.get(url)).json()["revision"]["entries"]
        assert entries[0]["arguments"]["card"]["eligible"] is True


async def test_revision_capped_by_the_turn_announces_no_eligible_ids(make_client):
    card = {"kind": "exercise", "title": "Exercice", "statement": "Inventé",
            "check": {"exercise": "6.1.1"}}
    client, _ = make_client(FakeLLM([[tool_call("display_board", {"card": card})], [Completed()]]),
                            discussion_max_entries=1)
    async with client:
        _key_pack(client.app)
        url = f"/api/courses/{COURSE_ID}/revision"
        revision = (await client.post(url, json={"chapter_ids": [CHAPTER_ID]})).json()["revision"]
        response = await client.post("/api/revision/turn", json={"course_id": COURSE_ID,
            "revision_id": revision["id"], "message": None})
        events = sse_frames(response.text)
        assert any(name == "board.set" and data["card"].get("exercise_id") for name, data in events)
        assert next(data for name, data in events if name == "turn.stored")["exercise_ids"] == []


async def test_section_summary_is_not_logged(make_client, caplog):
    secret = "answer_or_material_must_not_be_logged"
    llm = FakeLLM([[tool_call("start_section", {"section_id": "suites"}),
                    tool_call("complete_section", {"section_id": "suites", "summary": secret})],
                   [Completed()]])
    client, _ = make_client(llm)
    with caplog.at_level("INFO"):
        async with client:
            response = await client.post("/api/chat", json={**LESSON, "message": None})
    assert response.status_code == 200
    assert all(secret not in repr(record.__dict__) for record in caplog.records)


async def test_report_cannot_create_or_replay_a_forged_presentation(make_client):
    from sqlalchemy import func, select
    from app.db.models import ExercisePresentationRow

    client, _ = make_client(FakeLLM([]))
    card = {"kind": "exercise", "title": "Exercice", "statement": "Calcule.",
            "exercise_id": "f" * 32, "status": "agrees", "eligible": True}
    async with client:
        response = await client.post("/api/seance/report", json={**LESSON, "entries": [
            {"kind": "tool", "name": "display_board", "arguments": {"card": card}}]})
        assert response.status_code == 204
        restored = (await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance")).json()
        saved = restored["seance"]["entries"][0]["arguments"]["card"]
        assert not {"exercise_id", "status", "eligible"} & saved.keys()
        with client.app.state.repos.chapters._factory() as session:
            assert session.scalar(select(func.count()).select_from(ExercisePresentationRow)) == 0


async def test_two_chapter_revision_binds_and_submits_the_selected_chapter(make_client):
    from pathlib import Path
    from app.db.models import ExercisePresentationRow
    from tests.integration.test_revision_endpoint import add_chapter

    card = {"kind": "exercise", "title": "Exercice", "statement": "Inventé",
            "check": {"exercise": "6.1.2 b)", "chapter": 2}}
    client, _ = make_client(FakeLLM([[tool_call("display_board", {"card": card})], [Completed()]]))
    async with client:
        second = add_chapter(client, Path(__file__).parents[1] / "fixtures/chapters/suites")
        with client.app.state.repos.chapters._factory() as session:
            for chapter_id in (CHAPTER_ID, second):
                chapter = session.get(ChapterRow, chapter_id)
                chapter.pack = chapter.pack.replace("#### 6.1.2\n", "#### 6.1.2\n\na) Calcule.\nb) Calcule.\n", 1)
                chapter.pack = chapter.pack.replace("### 6.2", "**Clé b):** number 3\n\n### 6.2", 1)
                if chapter_id == second:
                    version = chapter.content_version
            session.commit()
        url = f"/api/courses/{COURSE_ID}/revision"
        revision = (await client.post(url, json={"chapter_ids": [CHAPTER_ID, second]})).json()["revision"]
        response = await client.post("/api/revision/turn", json={"course_id": COURSE_ID,
            "revision_id": revision["id"], "message": None})
        events = sse_frames(response.text)
        board = next(data for name, data in events if name == "board.set")["card"]
        assert next(data for name, data in events if name == "turn.stored")["exercise_ids"] == [board["exercise_id"]]
        with client.app.state.repos.chapters._factory() as session:
            row = session.get(ExercisePresentationRow, board["exercise_id"])
            assert (row.chapter_id, row.section_id, row.content_version) == (second, "sa-applications", version)
        submission = await client.post("/api/answers", json={"exercise_id": board["exercise_id"],
            "answer": "3", "source": "card", "request_id": "two-chapter-test"})
        assert submission.status_code == 200 and submission.json()["verdict"] == "correct"


async def test_parcours_message_id_is_stored_and_read(make_client):
    client, _ = make_client(FakeLLM([[Completed()]]))
    async with client:
        response = await client.post("/api/chat", json={**LESSON, "message": "Hello"})
        message_id = next(data for name, data in sse_frames(response.text) if name == "turn.stored")["message_id"]
        assert len(message_id) == 32
        entries = (await client.get(f"/api/courses/{COURSE_ID}/chapters/{CHAPTER_ID}/seance")).json()["seance"]["entries"]
        assert next(e for e in entries if e["kind"] == "learner")["id"] == message_id


async def test_revision_message_id_is_stored_and_read(make_client):
    client, _ = make_client(FakeLLM([[Completed()]]))
    async with client:
        url = f"/api/courses/{COURSE_ID}/revision"
        revision = (await client.post(url, json={"chapter_ids": [CHAPTER_ID]})).json()["revision"]
        response = await client.post("/api/revision/turn", json={"course_id": COURSE_ID, "revision_id": revision["id"], "message": "Hello"})
        message_id = next(data for name, data in sse_frames(response.text) if name == "turn.stored")["message_id"]
        assert len(message_id) == 32
        entries = (await client.get(url)).json()["revision"]["entries"]
        assert next(e for e in entries if e["kind"] == "learner")["id"] == message_id
