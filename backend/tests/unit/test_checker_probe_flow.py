"""The checker probe follows real multi-turn board events in both entry points."""
from pathlib import Path
import importlib.util
import json
from types import SimpleNamespace

import pytest

from app.api.schemas.chat import SubmissionEntry
from app.config import Settings
from app.providers.base import Completed, TextDelta
from app.services.prompts import PromptLibrary
from app.services.tutor_service import TutorService
from scripts.checker_probe import chapter_for, run_checker
from tests.conftest import tool_call
from tests.fixtures.fake_llm import FakeLLM


@pytest.fixture(autouse=True)
def inline_tool_execution(monkeypatch):
    async def inline(fn, *args):
        return fn(*args)
    monkeypatch.setattr("app.services.tutor_service.asyncio.to_thread", inline)

TITLE = {"kind": "title", "eyebrow": "Start", "title": "Wege", "objective": "Üben"}
CARD = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
UNBOUND = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe"}


def tools_round(*cards, start=False):
    calls = [tool_call("start_section", {"section_id": "uebungen"}, "start")] if start else []
    calls.extend(tool_call("display_board", {"card": card}, f"card-{index}") for index, card in enumerate(cards))
    return [*calls, Completed()]


def response(text):
    return [TextDelta(text), Completed()]


async def execute(kind, llm, monkeypatch, language="de"):
    monkeypatch.setattr(importlib.import_module("app.services.tools.bind"), "uuid4",
                        lambda: SimpleNamespace(hex="a" * 32))
    # Both entry points run the same checker probe.
    for index, events in enumerate(llm._rounds):
        if any(getattr(event, "name", None) == "display_board" and
               json.loads(event.arguments_json).get("card", {}).get("check") for event in events):
            llm._rounds.insert(index + 2, [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()])
            llm._rounds.insert(index + 4, response("Bitte gib nur die Antwort ein."))
            break
    if kind == "eval":
        path = Path(__file__).resolve().parents[3] / "evals/check_exercise.py"
        spec = importlib.util.spec_from_file_location("checker_eval_flow", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr("app.providers.hub._role_client", lambda *args, **kwargs: llm)
        await module.run("fake-key")
    else:
        settings = Settings(_env_file=None)
        prompts = PromptLibrary(settings.prompts_dir)
        await run_checker(TutorService(llm, prompts, settings), chapter_for(prompts, language), language)


@pytest.mark.parametrize("kind", ["checker", "eval"])
@pytest.mark.parametrize(("language", "confirmation"), [("fr", "Oui, vas-y."), ("en", "Yes, please."),
                                                      ("nl", "Ja, graag."), ("de", "Ja, gerne.")])
async def test_title_then_confirmation_then_bound_card(kind, language, confirmation, monkeypatch):
    if kind == "eval" and language != "de":
        pytest.skip("The acceptance eval uses German")
    llm = FakeLLM([tools_round(TITLE, start=True), response("Ready?"), tools_round(CARD), response("Your turn."),
                   response("Try again."), response("Well done.")])
    await execute(kind, llm, monkeypatch, language)
    assert {"role": "user", "content": confirmation} in llm.calls[2]["input"]
    assert len(llm.calls) == 8


@pytest.mark.parametrize("kind", ["checker", "eval"])
async def test_no_exercise_after_three_confirmations_fails(kind, monkeypatch):
    llm = FakeLLM([tools_round(TITLE, start=True), response("Bereit?"),
                   response("Noch?"), response("Noch?"), response("Noch?")])
    with pytest.raises(RuntimeError, match="no exercise card"):
        await execute(kind, llm, monkeypatch)
    assert len(llm.calls) == 5
    confirmations = [item for item in llm.calls[-1]["input"] if item.get("role") == "user" and item.get("content") == "Ja, gerne."]
    assert len(confirmations) == 3


@pytest.mark.parametrize("kind", ["checker", "eval"])
async def test_first_unbound_exercise_fails_even_if_a_bound_card_follows(kind, monkeypatch):
    llm = FakeLLM([tools_round(UNBOUND, CARD, start=True), response("Versuche es.")])
    with pytest.raises(RuntimeError, match="not bound"):
        await execute(kind, llm, monkeypatch)


@pytest.mark.parametrize("kind", ["checker", "eval"])
@pytest.mark.parametrize("after_correct", [False, True])
async def test_resent_bound_card_after_verdict_fails(kind, after_correct, monkeypatch):
    rounds = [tools_round(CARD, start=True), response("Los.")]
    if after_correct:
        rounds.append(response("Versuche es erneut."))
    rounds.extend([tools_round(CARD), response("Weiter.")])
    llm = FakeLLM(rounds)
    with pytest.raises(RuntimeError, match="card shown again after verdict"):
        await execute(kind, llm, monkeypatch)


@pytest.mark.parametrize("kind", ["checker", "eval"])
async def test_resent_unbound_card_after_verdict_fails(kind, monkeypatch):
    same_card = {"kind": "exercise", "title": "Weg", "statement":
                 "Rechne die Längen um.\nb) Ein Weg ist 2100 m lang, ein zweiter 1640 m. Wie lang sind beide zusammen? Gib die Länge mit Einheit an."}
    llm = FakeLLM([tools_round(CARD, start=True), response("Los."), tools_round(same_card), response("Weiter.")])
    with pytest.raises(RuntimeError, match="card shown again after verdict"):
        await execute(kind, llm, monkeypatch)


@pytest.mark.parametrize("kind", ["checker", "eval"])
async def test_leak_in_intermediate_opening_turn_fails(kind, monkeypatch):
    llm = FakeLLM([tools_round(TITLE, start=True), response("Bereit?"), response("Es sind 3740 m.")])
    with pytest.raises(RuntimeError, match="Solution leaked"):
        await execute(kind, llm, monkeypatch)


@pytest.mark.parametrize("kind", ["checker", "eval"])
async def test_third_confirmation_can_show_the_exercise(kind, monkeypatch):
    llm = FakeLLM([tools_round(TITLE, start=True), response("Bereit?"), response("Weiter?"),
                   response("Noch?"), tools_round(CARD), response("Los."),
                   response("Versuche es erneut."), response("Gut.")])
    await execute(kind, llm, monkeypatch)
    confirmations = [item for item in llm.calls[4]["input"] if item.get("role") == "user" and item.get("content") == "Ja, gerne."]
    assert len(confirmations) == 3


@pytest.mark.parametrize("kind", ["checker", "eval"])
async def test_later_unbound_card_does_not_replace_last_bound_id(kind, monkeypatch):
    seen = []
    original = TutorService.build_input

    def capture(self, chapter, entries, ctx):
        submissions = [entry for entry in entries if isinstance(entry, SubmissionEntry)]
        if submissions:
            seen.append(submissions[-1].exercise_id)
        return original(self, chapter, entries, ctx)

    monkeypatch.setattr(TutorService, "build_input", capture)
    llm = FakeLLM([tools_round(CARD, start=True), response("Los."), tools_round(UNBOUND), response("Weiter."),
                   response("Gut.")])
    await execute(kind, llm, monkeypatch)
    assert len(seen) == 3 and seen[0] == seen[1] == seen[2]
