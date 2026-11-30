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


@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
def test_refusals_in_course_language(language):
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
        assert exc.value.message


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
