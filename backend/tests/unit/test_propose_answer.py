import json
from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.api.schemas.chat import ToolEntry, stored_form
from app.api.schemas.seance import SeanceReportRequest
from app.api.stored import stored_entry
from app.domain.errors import ToolValidationError
from app.services.conversations import entries_from_events
from app.services.tool_events import event_of
from app.services.tools import registry
from app.services.tools.answer import ProposeAnswerArgs
from tests.fixtures.curricula import ctx_for


def args(answer="é  3740 m", exercise_id="id"):
    return json.dumps({"answer": answer, "exercise_id": exercise_id})


def context():
    return replace(ctx_for(), learner_message=("message", "Je pense e\u0301  \n3740 m !"),
                   eligible_exercise=lambda ident: ident == "id")


def test_proposal_roundtrip_and_model_replay():
    ctx = context()
    outcome = registry.execute("propose_answer", args(), ctx)
    event = event_of(outcome, "de")
    assert (event.exercise_id, event.answer, event.message_id) == ("id", "é  3740 m", "message")
    entry, = entries_from_events([event])
    assert stored_form(entry)["message_id"] == "message"
    shown = stored_entry(entry, "de", "parcours").model_dump()
    assert (shown["exercise_id"], shown["answer"], shown["message_id"]) == ("id", "é  3740 m", "message")
    assert registry.replay_output(entry, ctx) == registry.output_of(outcome)


@pytest.mark.parametrize(("language", "expected"), [
    ("fr", ("Aucune proposition nécessaire : cette réponse a été remise sur la carte et déjà vérifiée. Énonce le verdict de la soumission.", "La réponse doit reprendre une partie du message de l'élève.", "Cet exercice ne peut pas être proposé ici.")),
    ("en", ("No proposal is needed: this answer was submitted on the card and already checked. State the verdict from the submission entry.", "The answer must be part of the learner's message.", "This exercise cannot be proposed here.")),
    ("nl", ("Geen voorstel nodig: dit antwoord is op de kaart ingediend en al gecontroleerd. Noem het oordeel uit de inzending.", "Het antwoord moet een deel van het bericht van de leerling zijn.", "Deze oefening kan hier niet worden voorgesteld.")),
    ("de", ("Kein Vorschlag nötig: Diese Antwort wurde an der Karte abgegeben und ist bereits geprüft. Nenne das Urteil aus dem Abgabeeintrag.", "Die Antwort muss ein Teil der Nachricht sein.", "Diese Aufgabe kann hier nicht vorgeschlagen werden.")),
])
def test_refusals_in_course_language(language, expected):
    ctx = context()
    ctx.language = language
    for kind in ("missing", "absent", "ineligible", "same_turn"):
        ctx.learner_message = None if kind == "missing" else ("message", "Je pense 3740 m !")
        ctx.eligible_exercise = lambda _: kind != "ineligible"
        if kind == "same_turn":
            from app.domain.answers.presentations import PendingPresentation
            ctx.presentations.append(PendingPresentation("id", "c", "ch", "s", 1, {}, "material"))
        with pytest.raises(ToolValidationError) as exc:
            registry.execute("propose_answer", args("wrong" if kind == "absent" else "3740 m"), ctx)
        assert exc.value.message == expected[{"missing": 0, "absent": 1, "ineligible": 2, "same_turn": 2}[kind]]


@pytest.mark.parametrize("answer", ["", "x" * 201])
def test_answer_length(answer):
    with pytest.raises(ValidationError):
        ProposeAnswerArgs(exercise_id="id", answer=answer)


def test_refused_in_voice_discussion_and_reports():
    ctx = context()
    ctx.bind_checks = False
    with pytest.raises(ToolValidationError):
        registry.execute("propose_answer", args(), ctx)
    with pytest.raises(ToolValidationError):
        registry.execute("propose_answer", args(), ctx_for(mode="discussion"))
    assert all(d["name"] != "propose_answer" for d in registry.realtime_declarations())
    with pytest.raises(ValidationError):
        SeanceReportRequest.model_validate({"course_id": "a" * 32, "chapter_id": "b" * 32,
            "entries": [{"kind": "tool", "name": "propose_answer", "arguments": {}}]})
    with pytest.raises(ValidationError):
        ToolEntry(kind="tool", name="clear_board", message_id="x")


async def test_tutor_ends_turn_after_proposal(monkeypatch):
    from app.config import get_settings
    from app.providers.base import Completed
    from app.services import tutor_service
    from app.services.prompts import PromptLibrary
    from tests.conftest import tool_call
    from tests.fixtures.fake_llm import FakeLLM

    async def inline(fn, *args):
        return fn(*args)

    monkeypatch.setattr(tutor_service.asyncio, "to_thread", inline)
    llm = FakeLLM([[tool_call("propose_answer", {"exercise_id": "id", "answer": "3740 m"}), Completed()]])
    settings = get_settings()
    tutor = tutor_service.TutorService(llm, PromptLibrary(settings.prompts_dir), settings)
    events = [event async for event in tutor.run_turn([], context())]
    assert [event.event for event in events] == ["turn.start", "answer.proposed", "turn.end"]
    assert llm.rounds_used == 1


def test_unbound_board_replays_as_before():
    entry = ToolEntry(kind="tool", name="display_board", arguments={"card": {"kind": "exercise"}})
    assert registry.replay_output(entry, context()) == {"ok": True}


@pytest.mark.parametrize(("message", "answer", "accepted"), [
    ("374", "3", False), ("374", "74", False), ("374", "37", False),
    ("3 und 374", "3", True), ("374 und 3", "3", True),
    ("a) 3,8 cm, b) 6,7 km", "3,8 cm", True),
    ("Wert: -3!", "-3", True), ("éclair", "clair", False), ("x_3", "3", False),
])
def test_candidate_respects_word_boundaries(message, answer, accepted):
    ctx = context()
    ctx.learner_message = ("message", message)
    if accepted:
        assert registry.execute("propose_answer", args(answer), ctx).answer == answer
    else:
        with pytest.raises(ToolValidationError):
            registry.execute("propose_answer", args(answer), ctx)


@pytest.mark.parametrize(("language", "output"), [
    ("fr", "Proposition enregistrée pour confirmation."),
    ("en", "Proposal recorded for confirmation."),
    ("nl", "Voorstel opgeslagen ter bevestiging."),
    ("de", "Vorschlag zur Bestätigung gespeichert."),
])
def test_live_and_replayed_output_use_course_language(language, output):
    from app.services.history import to_provider_input

    ctx = context()
    ctx.language = language
    ctx.locale = "fr" if language != "fr" else "de"
    outcome = registry.execute("propose_answer", args(), ctx)
    assert registry.output_of(outcome) == {"ok": True, "result": output}
    entry, = entries_from_events([event_of(outcome)])
    items = to_provider_input([entry], 10000, ctx)
    results = [json.loads(item["output"]) for item in items if item.get("type") == "function_call_output"]
    assert results == [{"ok": True, "result": output}]


async def test_two_proposals_in_one_model_round_are_both_emitted(monkeypatch):
    from app.config import get_settings
    from app.providers.base import Completed
    from app.services import tutor_service
    from app.services.prompts import PromptLibrary
    from tests.conftest import tool_call
    from tests.fixtures.fake_llm import FakeLLM

    async def inline(fn, *args):
        return fn(*args)

    monkeypatch.setattr(tutor_service.asyncio, "to_thread", inline)
    ctx = context()
    ctx.learner_message = ("message", "a) 3,8 cm, b) 6,7 km")
    ctx.eligible_exercise = lambda ident: ident in {"a", "b"}
    llm = FakeLLM([[tool_call("propose_answer", {"exercise_id": "a", "answer": "3,8 cm"}),
                    tool_call("propose_answer", {"exercise_id": "b", "answer": "6,7 km"}), Completed()]])
    settings = get_settings()
    tutor = tutor_service.TutorService(llm, PromptLibrary(settings.prompts_dir), settings)
    events = [event async for event in tutor.run_turn([], ctx)]
    assert [event.event for event in events] == ["turn.start", "answer.proposed", "answer.proposed", "turn.end"]
    assert [(event.exercise_id, event.answer) for event in events[1:3]] == [("a", "3,8 cm"), ("b", "6,7 km")]
    assert llm.rounds_used == 1


async def test_submission_turn_refuses_proposal_then_ends_normally(monkeypatch):
    from app.config import get_settings
    from app.providers.base import Completed, TextDelta
    from app.services import tutor_service
    from app.services.prompts import PromptLibrary
    from tests.conftest import tool_call
    from tests.fixtures.fake_llm import FakeLLM

    async def inline(fn, *args):
        return fn(*args)

    monkeypatch.setattr(tutor_service.asyncio, "to_thread", inline)
    ctx = context()
    ctx.language = "de"
    ctx.learner_message = None
    llm = FakeLLM([[tool_call("propose_answer", {"exercise_id": "id", "answer": "3740 m"}), Completed()],
                   [TextDelta("Die Antwort ist nicht lesbar."), Completed()]])
    settings = get_settings()
    tutor = tutor_service.TutorService(llm, PromptLibrary(settings.prompts_dir), settings)
    events = [event async for event in tutor.run_turn([], ctx)]
    assert [event.event for event in events] == ["turn.start", "text.delta", "turn.end"]
    assert events[-1].reason == "end"
    outputs = [json.loads(item["output"]) for item in llm.calls[1]["input"] if item.get("type") == "function_call_output"]
    assert outputs == [{"ok": False, "error": "Kein Vorschlag nötig: Diese Antwort wurde an der Karte abgegeben und ist bereits geprüft. Nenne das Urteil aus dem Abgabeeintrag."}]
