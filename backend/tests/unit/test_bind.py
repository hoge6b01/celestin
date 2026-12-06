import json

import pytest

from app.domain.answers.keys import pack_keys
from app.domain.progress import Progress
from app.services.tools import registry
from tests.fixtures.curricula import ctx_for


def context():
    ctx = ctx_for()
    ctx.language = "de"
    ctx.mode = "parcours"
    ctx.chapter_id = "a" * 32
    ctx.course_id = "b" * 32
    ctx.content_version = 4
    ctx.progress = Progress(active="exos")
    ctx.presentation_section = "exos"
    ctx.pack = ("## 6. Aufgaben\n### 6.1\n#### 6.1.1\nBerechne 2+2.\n"
                "**Antwort:** 4\n**Schlüssel:** number 4 | solve x=4\n"
                "#### 6.1.2\nWelche Wahl? (A) Eins, (B) Zwei\n**Schlüssel:** choice A of A B\n")
    ctx.keys, issues = pack_keys(ctx.pack, "de", 6)
    assert not issues
    return ctx


def show(card, ctx):
    return registry.execute("display_board", json.dumps({"card": card}), ctx)


def test_pack_card_replaces_model_statement_and_creates_pending_presentation():
    ctx = context()
    result = show({"kind": "exercise", "title": "Aufgabe", "statement": "erfunden",
                   "check": {"exercise": "6.1.1"}}, ctx)
    assert result.card.statement == "Berechne 2+2."
    assert result.card.exercise_ref == "6.1.1"
    assert result.card.status == "agrees" and result.card.exercise_id == ctx.presentations[0].id
    assert registry.output_of(result) == {"exercise_id": result.card.exercise_id}
    from app.api.schemas.chat import ToolEntry
    entry = ToolEntry(kind="tool", name="display_board", arguments={"card": result.card.model_dump(mode="json")})
    assert registry.replay_output(entry, ctx) == registry.output_of(result)
    from app.api.stored import stored_entry
    from app.domain.board import clean_card
    shown = stored_entry(entry, "de", "parcours", eligibility={result.card.exercise_id: (True, None)})
    assert shown.arguments["card"]["exercise_ref"] == "6.1.1"
    assert "exercise_ref" not in clean_card(entry.arguments["card"])
    assert ctx.presentations[0].binding == {"exercise": "6.1.1"}
    assert ctx.presentations[0].content_version == 4
    assert "number 4" not in result.card.model_dump_json()


def test_key_in_statement_cannot_bind_a_card():
    ctx = context()
    ctx.pack = "## 6. Aufgaben\n#### 6.1.1\nBerechne: 4 ist gegeben.\n**Schlüssel:** number 4\n"
    ctx.keys, issues = pack_keys(ctx.pack, "de", 6)
    assert not ctx.keys and [issue.code for issue in issues] == ["pack.key_in_statement"]
    result = show({"kind": "exercise", "title": "Aufgabe", "statement": "Berechne.",
                   "check": {"exercise": "6.1.1"}}, ctx)
    assert getattr(result.card, "exercise_id", None) is None and not ctx.presentations


def test_binding_logs_only_ids_and_codes(caplog):
    ctx = context()
    secret = "private material and model text"
    with caplog.at_level("INFO"):
        bound = show({"kind": "exercise", "title": "A", "statement": secret,
                      "check": {"exercise": "6.1.1"}}, ctx)
        show({"kind": "exercise", "title": "A", "statement": secret,
              "check": {"exercise": "6.9.9"}}, ctx)
    records = [record for record in caplog.records if record.message in {"exercise_bound", "exercise_unbound"}]
    assert {record.message for record in records} == {"exercise_bound", "exercise_unbound"}
    assert next(record for record in records if record.message == "exercise_bound").exercise_id == bound.card.exercise_id
    assert all(secret not in repr(record.__dict__) and "number 4" not in repr(record.__dict__) for record in records)


def test_choice_uses_key_options_without_exposing_answer():
    ctx = context()
    result = show({"kind": "check_question", "question": "erfunden",
                   "options": [{"id": "B", "text": "Zwei"}, {"id": "A", "text": "Eins"}],
                   "check": {"exercise": "6.1.2"}}, ctx)
    assert result.card.question == "Welche Wahl? (A) Eins, (B) Zwei"
    assert [option.id for option in result.card.options] == ["A", "B"]
    assert [option.text for option in result.card.options] == ["A", "B"]
    assert "correct_option_id" not in result.card.model_dump()


def test_variant_generates_statement_and_is_computed():
    ctx = context()
    result = show({"kind": "exercise", "title": "Variante", "statement": "erfunden",
                   "check": {"task": {"kind": "number", "evaluate": "2*x", "at": "3", "variable": "x"}}}, ctx)
    assert "2·x" in result.card.statement and "erfunden" not in result.card.statement
    assert result.card.status == "computed" and len(ctx.presentations) == 1


@pytest.mark.parametrize("ref", ["6.9.9", "6.1.1"])
def test_unknown_or_incompatible_key_is_unbound(ref):
    ctx = context()
    result = show({"kind": "check_question", "question": "Frage", "options": [
        {"id": "X", "text": "Ja"}, {"id": "Y", "text": "Nein"}], "check": {"exercise": ref}}, ctx)
    assert result.output and "nicht automatisch prüfbar" in result.output
    assert not ctx.presentations and not hasattr(result.card, "exercise_id")


def test_choice_texts_come_from_material_even_when_model_swaps_values():
    ctx = context()
    ctx.pack = ctx.pack.replace("Welche Wahl? (A) Eins, (B) Zwei\n**Schlüssel:** choice A of A B",
                                "Welche Zahl? (A) 3, (B) 4, (C) 5\n**Schlüssel:** choice B of A B C")
    ctx.keys, issues = pack_keys(ctx.pack, "de", 6)
    assert not issues
    result = show({"kind": "check_question", "question": "modellfrage",
                   "options": [{"id": "A", "text": "5"}, {"id": "B", "text": "3"},
                               {"id": "C", "text": "4"}],
                   "check": {"exercise": "6.1.2"}}, ctx)
    assert result.card.question == "Welche Zahl? (A) 3, (B) 4, (C) 5"
    assert [(option.id, option.text) for option in result.card.options] == [("A", "A"), ("B", "B"), ("C", "C")]
    assert result.card.exercise_id and ctx.presentations[0].binding == {"exercise": "6.1.2"}


def test_choice_without_options_in_material_stays_unbound():
    ctx = context()
    ctx.pack = ctx.pack.replace(" (A) Eins, (B) Zwei", "")
    ctx.keys, _ = pack_keys(ctx.pack, "de", 6)
    result = show({"kind": "check_question", "question": "Frage", "options": [
        {"id": "A", "text": "Ja"}, {"id": "B", "text": "Nein"}], "check": {"exercise": "6.1.2"}}, ctx)
    assert result.output and not ctx.presentations and not hasattr(result.card, "exercise_id")


@pytest.mark.parametrize("language,reason", [("fr", "aucune clé"), ("en", "no usable key"),
                                             ("nl", "geen bruikbare sleutel"), ("de", "kein verwendbarer Schlüssel")])
def test_unbound_reason_is_in_the_course_language(language, reason):
    ctx = context()
    ctx.language = language
    result = show({"kind": "exercise", "title": "A", "statement": "Original",
                   "check": {"exercise": "6.9.9"}}, ctx)
    assert reason in result.output and not ctx.presentations


def test_disagreeing_key_shows_notice_and_no_presentation():
    ctx = context()
    ctx.pack = ctx.pack.replace("solve x=4", "solve x=3")
    ctx.keys, _ = pack_keys(ctx.pack, "de", 6)
    result = show({"kind": "exercise", "title": "A", "statement": "x", "check": {"exercise": "6.1.1"}}, ctx)
    assert result.card.status == "needs_review" and result.card.exercise_id is None
    assert result.output and not ctx.presentations


def test_voice_ignores_check():
    ctx = context()
    ctx.bind_checks = False
    result = show({"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.1.1"}}, ctx)
    assert result.card.statement == "Original" and result.card.check is None and not ctx.presentations


def test_review_binds_to_opened_section_even_if_progress_has_another_active_section():
    ctx = context()
    ctx.progress = Progress(done=frozenset({"exos"}), active="intro")
    ctx.presentation_section = "intro"
    registry.execute("start_section", json.dumps({"section_id": "exos"}), ctx)
    result = show({"kind": "exercise", "title": "A", "statement": "Original",
                   "check": {"exercise": "6.1.1"}}, ctx)
    assert ctx.progress.active == "intro" and result.card.exercise_id
    assert ctx.presentations[0].section_id == "exos"


def _revision_context(*, pool: bool = False, duplicate: bool = False):
    from app.domain.revision import RevisionChapter, RevisionScope
    from app.services.tools.context import TurnContext

    original = context()
    section = original.curriculum.get("exos")
    if pool:
        section = section.model_copy(update={"exercises": ["§6.1"]})
    curriculum = original.curriculum.model_copy(update={"sections": [section]})
    chapter = RevisionChapter(number=1, id=original.chapter_id, title="Test", version=4,
                              pack=original.pack, curriculum=curriculum, keys=original.keys)
    chapters = (chapter, chapter) if duplicate else (chapter,)
    scope = RevisionScope(id="r" * 32, course_id=original.course_id, chapters=chapters)
    return TurnContext(mode="revision", revision=scope, course_id=original.course_id, language="de")


def test_revision_material_key_is_resolved_from_section_pool():
    ctx = _revision_context(pool=True)
    result = show({"kind": "exercise", "title": "A", "statement": "Original",
                   "check": {"exercise": "6.1.1"}}, ctx)
    assert result.card.exercise_id and ctx.presentations[0].section_id == "exos"


def test_revision_variant_binds_only_with_one_possible_section():
    card = {"kind": "exercise", "title": "A", "statement": "Original",
            "check": {"task": {"kind": "number", "evaluate": "2*x", "at": "3", "variable": "x"}}}
    unique = _revision_context()
    assert show(card, unique).card.status == "computed" and len(unique.presentations) == 1
    ambiguous = _revision_context(duplicate=True)
    result = show(card, ambiguous)
    assert result.output and not ambiguous.presentations and not hasattr(result.card, "exercise_id")


def test_revision_variant_with_two_distinct_sections_stays_unbound():
    from dataclasses import replace

    ctx = _revision_context()
    chapter = ctx.scope.chapters[0]
    other_section = chapter.curriculum.sections[0].model_copy(update={"id": "other"})
    curriculum = chapter.curriculum.model_copy(update={"sections": [chapter.curriculum.sections[0], other_section]})
    ctx.revision = replace(ctx.scope, chapters=(replace(chapter, curriculum=curriculum),))
    result = show({"kind": "exercise", "title": "A", "statement": "Original",
                   "check": {"task": {"kind": "number", "evaluate": "2*x", "at": "3", "variable": "x"}}}, ctx)
    assert result.output and not ctx.presentations and not hasattr(result.card, "exercise_id")


def test_revision_ambiguous_material_reference_is_unbound():
    ctx = _revision_context(duplicate=True)
    result = show({"kind": "exercise", "title": "A", "statement": "Original",
                   "check": {"exercise": "6.1.1"}}, ctx)
    assert result.output and not ctx.presentations and not hasattr(result.card, "exercise_id")


def test_report_drops_legacy_and_server_owned_card_fields():
    from app.api.schemas.seance import SeanceReportRequest

    card = {"kind": "check_question", "question": "Frage", "options": [
        {"id": "A", "text": "Ja"}, {"id": "B", "text": "Nein"}],
        "correct_option_id": "A", "feedback": "Richtig", "exercise_id": "f" * 32,
        "status": "agrees", "eligible": True, "reason": "forged"}
    request = SeanceReportRequest.model_validate({"course_id": "a" * 32, "chapter_id": "b" * 32,
        "entries": [{"kind": "tool", "name": "display_board", "arguments": {"card": card}}]})
    kept = request.entries[0].arguments["card"]
    assert not {"correct_option_id", "feedback", "exercise_id", "status", "eligible", "reason"} & kept.keys()


def _subquestion_context():
    ctx = context()
    ctx.pack += ("#### 6.1.3\nRechne um.\na) 4000 mg in g.\nb) 2000 mg in g.\n"
                 "**Antwort a):** 4 g\n**Schlüssel a):** number 4 g form unit\n"
                 "**Schlüssel b):** number 2 g form unit\n")
    ctx.keys, issues = pack_keys(ctx.pack, "de", 6)
    assert not issues
    return ctx


@pytest.mark.parametrize("reference", ["6.1.3 a)", "6.1.3a)", "6.1.3  a)", "§6.1.3a)", "§ 6.1.3   a)"])
def test_subquestion_reference_is_normalised_before_binding(reference):
    ctx = _subquestion_context()
    result = show({"kind": "exercise", "title": "Umrechnen", "statement": "x",
                   "check": {"exercise": reference}}, ctx)
    assert result.card.exercise_id
    assert ctx.presentations[0].binding == {"exercise": "6.1.3 a)"}
    assert "4000 mg" in result.card.statement and "2000 mg" not in result.card.statement


def test_key_refusal_lists_only_references_and_logs_rejected_ref(caplog):
    ctx = _subquestion_context()
    with caplog.at_level("INFO"):
        result = show({"kind": "exercise", "title": "A", "statement": "PRIVATE",
                       "check": {"exercise": "§6.9.9a)"}}, ctx)
    assert "6.1.3 a)" in result.output and "6.1.3 b)" in result.output
    assert "4 g" not in result.output and "2 g" not in result.output and "PRIVATE" not in result.output
    record = next(r for r in caplog.records if r.message == "exercise_unbound")
    assert record.reason == "key" and record.exercise_ref == "§6.9.9a)"
    assert "4 g" not in repr(record.__dict__) and "PRIVATE" not in repr(record.__dict__)
    fixed = show({"kind": "exercise", "title": "A", "statement": "PRIVATE",
                  "check": {"exercise": "6.1.3a)"}}, ctx)
    assert fixed.card.exercise_id and ctx.presentations[-1].binding == {"exercise": "6.1.3 a)"}


def test_revision_normalises_subquestion_and_reports_available_refs():
    from dataclasses import replace

    original = _subquestion_context()
    ctx = _revision_context(pool=True)
    chapter = ctx.scope.chapters[0]
    ctx.revision = replace(ctx.scope, chapters=(replace(chapter, pack=original.pack, keys=original.keys),))
    card = {"kind": "exercise", "title": "A", "statement": "x", "check": {"exercise": "§6.1.3a)"}}
    assert show(card, ctx).card.exercise_id
    assert ctx.presentations[-1].binding == {"exercise": "6.1.3 a)"}
    card["check"] = {"exercise": "6.9.9"}
    result = show(card, ctx)
    assert "6.1.3 a)" in result.output and "4 g" not in result.output


async def test_tutor_can_correct_unknown_reference_in_same_turn():
    from app.api.schemas.events import BoardSetEvent
    from app.config import Settings
    from app.providers.base import Completed, TextDelta
    from app.services.prompts import PromptLibrary
    from app.services.tutor_service import TutorService
    from tests.conftest import tool_call
    from tests.fixtures.fake_llm import FakeLLM

    ctx = _subquestion_context()
    original = {"kind": "exercise", "title": "A", "statement": "x", "check": {"exercise": "6.1.3"}}
    corrected = {**original, "check": {"exercise": "6.1.3a)"}}
    llm = FakeLLM([[tool_call("display_board", {"card": original}, "bad"), Completed()],
                   [tool_call("display_board", {"card": corrected}, "fixed"), Completed()],
                   [TextDelta("Versuche es."), Completed()]])
    settings = Settings(_env_file=None)
    tutor = TutorService(llm, PromptLibrary(settings.prompts_dir), settings)
    events = [event async for event in tutor.run_turn([{"role": "user", "content": "Aufgabe"}], ctx)]
    responses = [item for item in llm.calls[1]["input"] if item.get("type") == "function_call_output"]
    assert responses and "6.1.3 a)" in responses[-1]["output"] and "6.1.3 b)" in responses[-1]["output"]
    assert "4 g" not in responses[-1]["output"] and "2 g" not in responses[-1]["output"]
    boards = [event.card for event in events if isinstance(event, BoardSetEvent)]
    assert len(boards) == 2 and boards[-1].exercise_id
    assert ctx.presentations[-1].binding == {"exercise": "6.1.3 a)"}


def test_revision_colliding_references_require_chapter():
    from dataclasses import replace

    ctx = _revision_context(pool=True)
    first = ctx.scope.chapters[0]
    second = replace(first, number=2, id="c" * 32, version=7)
    ctx.revision = replace(ctx.scope, chapters=(first, second))
    card = {"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.1.2"}}
    assert show(card, ctx).output and not ctx.presentations
    card["check"]["chapter"] = 2
    assert show(card, ctx).card.exercise_id
    result = ctx.presentations[-1]
    assert (result.chapter_id, result.section_id, result.content_version) == (second.id, "exos", 7)


def test_revision_explicit_location_and_invalid_location():
    from dataclasses import replace

    ctx = _revision_context(pool=True)
    first = ctx.scope.chapters[0]
    second = replace(first, number=2, id="c" * 32)
    ctx.revision = replace(ctx.scope, chapters=(first, second))
    card = {"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.1.2", "chapter": 3}}
    assert "unbekanntes Kapitel" in show(card, ctx).output
    card["check"] = {"exercise": "6.1.2", "chapter": 2, "section": "wrong"}
    assert "Abschnitt" in show(card, ctx).output
    card["check"] = {"task": {"kind": "number", "evaluate": "2*x", "at": "3", "variable": "x"}, "chapter": 2}
    assert show(card, ctx).output and not ctx.presentations
    card["check"]["section"] = "exos"
    assert show(card, ctx).card.status == "computed"
    assert ctx.presentations[-1].chapter_id == second.id


def test_parcours_ignores_revision_location():
    ctx = context()
    card = {"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.1.1", "chapter": 40, "section": "other"}}
    assert show(card, ctx).card.exercise_id
    assert ctx.presentations[-1].section_id == "exos"


def test_check_spec_old_cards_and_chapter_bounds():
    from pydantic import ValidationError
    from app.domain.board import CheckSpec

    assert CheckSpec.model_validate({"exercise": "6.1.2"}).chapter is None
    assert CheckSpec(chapter=40).chapter == 40
    with pytest.raises(ValidationError):
        CheckSpec(chapter=41)


@pytest.mark.parametrize("language,label", [("fr", "Chapitre"), ("en", "Chapter"), ("nl", "Hoofdstuk"), ("de", "Kapitel")])
def test_revision_unknown_ref_lists_refs_per_chapter(language, label):
    from dataclasses import replace

    ctx = _revision_context(pool=True)
    first = ctx.scope.chapters[0]
    ctx.revision = replace(ctx.scope, chapters=(first, replace(first, number=2, id="c" * 32)))
    ctx.language = language
    result = show({"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.9.9"}}, ctx)
    assert f"{label} 1: 6.1.1, 6.1.2" in result.output
    assert f"{label} 2: 6.1.1, 6.1.2" in result.output


def test_revision_named_section_must_cover_ref():
    from dataclasses import replace

    ctx = _revision_context(pool=True)
    chapter = ctx.scope.chapters[0]
    other = chapter.curriculum.sections[0].model_copy(update={"id": "other", "exercises": ["6.9.1"]})
    curriculum = chapter.curriculum.model_copy(update={"sections": [chapter.curriculum.sections[0], other]})
    ctx.revision = replace(ctx.scope, chapters=(replace(chapter, curriculum=curriculum),))
    card = {"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.1.2", "chapter": 1, "section": "other"}}
    assert show(card, ctx).output and not ctx.presentations


@pytest.mark.parametrize("language,parts", [
    ("fr", ("chapitres 1, 2", "indique chapter")),
    ("en", ("chapters 1, 2", "provide chapter")),
    ("nl", ("hoofdstukken 1, 2", "geef chapter op")),
    ("de", ("Kapitel 1, 2", "gib chapter an")),
])
def test_ambiguous_reference_explains_chapter_choice(language, parts):
    from dataclasses import replace
    ctx = _revision_context(pool=True)
    first = ctx.scope.chapters[0]
    ctx.revision = replace(ctx.scope, chapters=(first, replace(first, number=2, id="c" * 32)))
    ctx.language = language
    result = show({"kind": "exercise", "title": "A", "statement": "Original", "check": {"exercise": "6.1.2"}}, ctx)
    assert all(part in result.output for part in parts) and not ctx.presentations
