"""Exercise-result transaction and versioned repository behaviour."""
import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from app.db.models import AnswerSubmissionRow, ConversationRow, ExerciseResultRow, RevisionResultRow
from app.domain.answers.kinds import Checked
from app.domain.errors import TutorError
from tests.conftest import CHAPTER_ID, COURSE_ID
from tests.fixtures.fake_llm import FakeLLM
from tests.integration.test_answers_route import _presentation


def _counts(client):
    with client.app.state.repos.chapters._factory() as session:
        return tuple(session.scalar(select(func.count()).select_from(model)) for model in
                     (AnswerSubmissionRow, ExerciseResultRow, RevisionResultRow))


def _submit(client, ident, verdict, request="request-1"):
    repo = client.app.state.repos.conversations
    presentation, live = repo.presentation_for_submission(client.user["id"], ident)
    return repo.store_submission(client.user["id"], ident, request, "1", "card",
        Checked(verdict, "number", "material"), live.id, live.entry_count, max_entries=400, max_chars=200000)


@pytest.mark.parametrize("verdict,recorded", [("correct", True), ("incorrect", True), ("precision", True),
    ("unit_differs", True), ("form_differs", True), ("unreadable", False), ("undecided", False), ("form_unchecked", False)])
def test_revision_only_records_allowed_verdicts_and_retry_is_idempotent(make_client, verdict, recorded):
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode="revision")
    first = _submit(client, ident, verdict)
    second = _submit(client, ident, verdict)
    assert first.id == second.id
    assert _counts(client) == (1, int(recorded), 0)


def test_parcours_does_not_record_result(make_client):
    client, _ = make_client(FakeLLM([]))
    _submit(client, _presentation(client), "correct")
    assert _counts(client) == (1, 0, 0)


def test_result_insert_failure_rolls_back_submission_and_transcript(make_client):
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode="revision")
    repo = client.app.state.repos.conversations
    _, live = repo.presentation_for_submission(client.user["id"], ident)
    def fail(*args):
        raise IntegrityError("failure", {}, None)
    event.listen(ExerciseResultRow, "before_insert", fail)
    try:
        with pytest.raises(TutorError):
            _submit(client, ident, "correct")
    finally:
        event.remove(ExerciseResultRow, "before_insert", fail)
    assert _counts(client) == (0, 0, 0)
    _, after = repo.presentation_for_submission(client.user["id"], ident)
    assert after.entry_count == live.entry_count


def test_latest_version_and_conversation_deletion(make_client):
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode="revision")
    _submit(client, ident, "correct", "one")
    _submit(client, ident, "incorrect", "two")
    repos = client.app.state.repos
    assert repos.exercise_results.latest(client.user["id"], COURSE_ID, {CHAPTER_ID: 2}) == []
    rows = repos.exercise_results.latest(client.user["id"], COURSE_ID, {CHAPTER_ID: 1})
    assert len(rows) == 1 and rows[0].verdict == "incorrect"
    with repos.chapters._factory() as session:
        result = session.scalar(select(ExerciseResultRow))
        session.delete(session.get(ConversationRow, result.conversation_id))
        session.commit()
    with repos.chapters._factory() as session:
        assert all(row.conversation_id is None for row in session.scalars(select(ExerciseResultRow)))


def test_revision_full_and_busy_leave_no_results(make_client):
    from app.domain.errors import ConversationBusy, ExerciseUnavailable
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode="revision")
    repo = client.app.state.repos.conversations
    _, live = repo.presentation_for_submission(client.user["id"], ident)
    checked = Checked("correct", "number", "material")
    with pytest.raises(ExerciseUnavailable):
        repo.store_submission(client.user["id"], ident, "full", "1", "card", checked, live.id,
                              live.entry_count, max_entries=live.entry_count, max_chars=200000)
    with pytest.raises(ConversationBusy):
        repo.store_submission(client.user["id"], ident, "busy", "1", "card", checked, live.id,
                              live.entry_count + 1, max_entries=400, max_chars=200000)
    assert _counts(client) == (0, 0, 0)


def test_variant_task_is_recorded_and_latest_is_read(make_client):
    client, _ = make_client(FakeLLM([]))
    task = {"kind": "number", "solve": None, "evaluate": "2*x", "at": "3", "variable": "x", "round": None}
    ident = _presentation(client, mode="revision", status="computed", binding={"task": task, "kind": "number", "rule": {"mode": "exact", "round": None}})
    repo = client.app.state.repos.conversations
    _, live = repo.presentation_for_submission(client.user["id"], ident)
    repo.store_submission(client.user["id"], ident, "variant", "6", "card", Checked("correct", "number", "computed"),
                          live.id, live.entry_count, max_entries=400, max_chars=200000)
    result = client.app.state.repos.exercise_results.latest(client.user["id"], COURSE_ID, {CHAPTER_ID: 1})
    assert len(result) == 1 and result[0].exercise_ref is None and result[0].task == task
    assert result[0].task_text and "2·x" in result[0].task_text


@pytest.mark.parametrize("table", ["users", "chapters"])
def test_result_and_override_cascade_on_deletion(make_client, table):
    from sqlalchemy import text
    client, _ = make_client(FakeLLM([]))
    _submit(client, _presentation(client, mode="revision"), "correct")
    repos = client.app.state.repos
    repos.exercise_label_overrides.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.1", True)
    with repos.chapters._factory() as session:
        session.execute(text(f"delete from {table} where id=:id"), {"id": client.user["id"] if table == "users" else CHAPTER_ID})
        session.commit()
        assert session.scalar(select(func.count()).select_from(ExerciseResultRow)) == 0
        assert not repos.exercise_label_overrides.current(client.user["id"], COURSE_ID, {CHAPTER_ID: 1})


def test_override_survives_progress_reset(make_client):
    client, _ = make_client(FakeLLM([]))
    repos = client.app.state.repos
    repos.exercise_label_overrides.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.1", True)
    repos.progress.reset(client.user["id"], CHAPTER_ID)
    assert repos.exercise_label_overrides.current(client.user["id"], COURSE_ID, {CHAPTER_ID: 1}) == {(CHAPTER_ID, "6.1.1"): True}


def test_variant_results_group_by_rendered_task_text(make_client):
    client, _ = make_client(FakeLLM([]))
    task = {"kind": "number", "solve": None, "evaluate": "2*x", "at": "3", "variable": "x", "round": None}
    ident = _presentation(client, mode="revision", status="computed", binding={"task": task, "kind": "number", "rule": {"mode": "exact", "round": None}})
    _submit(client, ident, "correct", "one")
    _submit(client, ident, "incorrect", "two")
    repos = client.app.state.repos
    with repos.chapters._factory() as session:
        rows = list(session.scalars(select(ExerciseResultRow).order_by(ExerciseResultRow.id)))
        rows[0].task = {**rows[0].task, "kind": "expression"}
        session.commit()
    results = repos.exercise_results.latest(client.user["id"], COURSE_ID, {CHAPTER_ID: 1})
    assert len(results) == 1 and results[0].verdict == "incorrect"


def test_unreadable_variant_is_skipped_without_logging_content(make_client, caplog):
    client, _ = make_client(FakeLLM([]))
    task = {"kind": "number", "solve": None, "evaluate": "2*x", "at": "3", "variable": "x", "round": None}
    ident = _presentation(client, mode="revision", status="computed", binding={"task": task, "kind": "number", "rule": {"mode": "exact", "round": None}})
    _submit(client, ident, "correct", "one")
    _submit(client, ident, "incorrect", "two")
    repos = client.app.state.repos
    secret = "private_bad_task_content"
    with repos.chapters._factory() as session:
        rows = list(session.scalars(select(ExerciseResultRow).order_by(ExerciseResultRow.id)))
        bad_id = rows[1].id
        rows[1].task = {"evaluate": secret}
        session.commit()
    with caplog.at_level("WARNING"):
        results = repos.exercise_results.latest(client.user["id"], COURSE_ID, {CHAPTER_ID: 1})
    assert len(results) == 1 and results[0].task_text and results[0].verdict == "correct"
    record = next(r for r in caplog.records if r.message == "exercise_result_unreadable")
    assert record.exercise_result_id == bad_id
    assert all(secret not in repr(r.__dict__) for r in caplog.records)


def test_invalid_json_variant_is_skipped_without_content_in_log(make_client, caplog):
    from sqlalchemy import text
    client, _ = make_client(FakeLLM([]))
    task = {"kind": "number", "solve": None, "evaluate": "2*x", "at": "3", "variable": "x", "round": None}
    ident = _presentation(client, mode="revision", status="computed", binding={"task": task, "kind": "number", "rule": {"mode": "exact", "round": None}})
    _submit(client, ident, "correct")
    repos = client.app.state.repos
    with repos.chapters._factory() as session:
        result_id = session.scalar(select(ExerciseResultRow.id))
        session.execute(text("update exercise_results set task=:broken where id=:id"), {"broken": "{PRIVATE_BAD_JSON", "id": result_id})
        session.commit()
    with caplog.at_level("WARNING"):
        assert repos.exercise_results.latest(client.user["id"], COURSE_ID, {CHAPTER_ID: 1}) == []
    assert any(r.message == "exercise_result_unreadable" and r.exercise_result_id == result_id for r in caplog.records)
    assert all("PRIVATE_BAD_JSON" not in repr(r.__dict__) for r in caplog.records)


def test_revision_scope_applies_material_label_and_overrides(make_client):
    from app.db.models import ChapterRow
    from app.services.chapters import CurriculumCache
    from app.services.revision import RevisionService
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode="revision")
    _submit(client, ident, "correct")
    repos = client.app.state.repos
    with repos.chapters._factory() as session:
        chapter = session.get(ChapterRow, CHAPTER_ID)
        chapter.pack = chapter.pack.replace("#### 6.1.1\n", "#### 6.1.1\n**Rappel:** Revoir\n", 1)
        result = session.scalar(select(ExerciseResultRow))
        result.exercise_ref = "6.1.1 a)"
        session.commit()
    course = repos.courses.get_owned(client.user["id"], COURSE_ID)
    service = RevisionService(repos, client.app.state.settings, CurriculumCache())
    conversation = repos.conversations.live_revision(client.user["id"], COURSE_ID)
    def checked():
        scope = service.open_revision(client.user["id"], course, conversation.id).scope
        return next(iter(scope.checked.values()))[0]
    assert checked().review and checked().review_source == "material"
    repos.exercise_label_overrides.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.1", False)
    assert not checked().review and checked().review_source == "student"
    repos.exercise_label_overrides.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.1", None)
    assert checked().review and checked().review_source == "material"


def test_review_override_normalises_part_to_exercise(make_client):
    client, _ = make_client(FakeLLM([]))
    repo = client.app.state.repos.exercise_label_overrides
    repo.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.2 a)", True)
    assert repo.current(client.user["id"], COURSE_ID, {CHAPTER_ID: 1}) == {(CHAPTER_ID, "6.1.2"): True}
    repo.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.2 b)", False)
    assert repo.current(client.user["id"], COURSE_ID, {CHAPTER_ID: 1}) == {(CHAPTER_ID, "6.1.2"): False}


def test_revision_override_on_exercise_applies_to_both_parts(make_client):
    from app.services.chapters import CurriculumCache
    from app.services.revision import RevisionService
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode="revision")
    _submit(client, ident, "correct", "a")
    _submit(client, ident, "incorrect", "b")
    repos = client.app.state.repos
    with repos.chapters._factory() as session:
        rows = list(session.scalars(select(ExerciseResultRow).order_by(ExerciseResultRow.id)))
        rows[0].exercise_ref, rows[1].exercise_ref = "6.1.1 a)", "6.1.1 b)"
        session.commit()
    repos.exercise_label_overrides.set(client.user["id"], COURSE_ID, CHAPTER_ID, 1, "6.1.1 a)", True)
    course = repos.courses.get_owned(client.user["id"], COURSE_ID)
    live = repos.conversations.live_revision(client.user["id"], COURSE_ID)
    scope = RevisionService(repos, client.app.state.settings, CurriculumCache()).open_revision(client.user["id"], course, live.id).scope
    checked = [item for group in scope.checked.values() for item in group]
    assert {item.exercise_ref for item in checked} == {"6.1.1 a)", "6.1.1 b)"}
    assert all(item.review and item.review_source == "student" for item in checked)


def test_review_label_validates_headings_without_rechecking_keys(make_client, monkeypatch):
    from app.services.chapters import CurriculumCache
    from app.services.revision import RevisionService
    import app.domain.pack as pack_module
    import app.services.chapters as chapters_module
    client, _ = make_client(FakeLLM([]))
    repos = client.app.state.repos
    course = repos.courses.get_owned(client.user["id"], COURSE_ID)
    service = RevisionService(repos, client.app.state.settings, CurriculumCache())
    def forbid(*args, **kwargs):
        raise AssertionError("keys must not be recomputed")
    monkeypatch.setattr(pack_module, "index_pack", forbid)
    monkeypatch.setattr(chapters_module, "parse_pack", forbid)
    service.set_review_label(client.user["id"], course, CHAPTER_ID, "6.1.1 a)", True)
    assert repos.exercise_label_overrides.current(client.user["id"], COURSE_ID, {CHAPTER_ID: 1}) == {(CHAPTER_ID, "6.1.1"): True}
    with pytest.raises(ValueError):
        service.set_review_label(client.user["id"], course, CHAPTER_ID, "6.9.9", True)


@pytest.mark.parametrize("mode", ["parcours", "revision"])
def test_chat_submission_records_message_and_revision_result(make_client, mode):
    from app.domain.errors import RequestConflict
    client, _ = make_client(FakeLLM([]))
    ident = _presentation(client, mode=mode)
    repo = client.app.state.repos.conversations
    _, live = repo.presentation_for_submission(client.user["id"], ident)
    args = (client.user["id"], ident, "chat-request", "1", "chat", Checked("correct", "number", "material"), live.id, live.entry_count)
    first = repo.store_submission(*args, max_entries=400, max_chars=200000, message_id="learner-id")
    retry = repo.store_submission(*args, max_entries=400, max_chars=200000, message_id="learner-id")
    assert first.id == retry.id and first.message_id == "learner-id"
    with pytest.raises(RequestConflict):
        repo.store_submission(*args, max_entries=400, max_chars=200000, message_id="different")
    _, current = repo.presentation_for_submission(client.user["id"], ident)
    assert current.entries[-1]["message_id"] == "learner-id"
    assert _counts(client) == (1, int(mode == "revision"), 0)


@pytest.mark.parametrize("mode", ["parcours", "revision"])
def test_chat_answer_service_checks_and_records(make_client, mode):
    from app.domain.errors import RequestConflict
    from app.services.answers import AnswerService

    client, _ = make_client(FakeLLM([]), language="de")
    ident = _presentation(client, mode=mode)
    app = client.app
    service = AnswerService(app.state.repos, app.state.curricula, app.state.settings)
    first = service.submit(client.user["id"], ident, "request", "374", "chat", "message")
    assert first.verdict == "correct" and first.message_id == "message"
    assert service.submit(client.user["id"], ident, "request", "374", "chat", "message").id == first.id
    with pytest.raises(RequestConflict):
        service.submit(client.user["id"], ident, "request", "374", "chat", "other")
    assert _counts(client) == (1, int(mode == "revision"), 0)
