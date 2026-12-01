"""Checker probes run through the real turn loop with a fake model in every language."""
import pytest
from importlib import import_module
from types import SimpleNamespace


@pytest.fixture(autouse=True)
def fixed_exercise_id(monkeypatch):
    monkeypatch.setattr(import_module("app.services.tools.bind"), "uuid4", lambda: SimpleNamespace(hex="a" * 32))

    async def inline(fn, *args):
        return fn(*args)

    monkeypatch.setattr(import_module("app.services.tutor_service").asyncio, "to_thread", inline)

from app.config import Settings
from app.providers.base import Completed, TextDelta
from app.services.prompts import PromptLibrary
from app.services.tutor_service import TutorService
from scripts.checker_probe import chapter_for, run_checker
from tests.conftest import tool_call
from tests.fixtures.fake_llm import FakeLLM


@pytest.mark.parametrize(("language", "wrong", "correct"), [
    ("fr", "Réponse à 6.1.3 b) : « 374 » — Vérificateur : incorrect ; source : solution du matériel.",
     "Réponse à 6.1.3 b) : « 3740 m » — Vérificateur : correct ; source : solution du matériel."),
    ("en", "Answer to 6.1.3 b): “374” — Checker: incorrect; basis: material solution.",
     "Answer to 6.1.3 b): “3740 m” — Checker: correct; basis: material solution."),
    ("nl", "Antwoord bij 6.1.3 b): ‘374’ — Controle: onjuist; bron: oplossing in het materiaal.",
     "Antwoord bij 6.1.3 b): ‘3740 m’ — Controle: juist; bron: oplossing in het materiaal."),
    ("de", "Antwort zu 6.1.3 b): „374“ — Prüfer: falsch; Grundlage: Lösung im Material.",
     "Antwort zu 6.1.3 b): „3740 m“ — Prüfer: richtig; Grundlage: Lösung im Material."),
])
async def test_checker_probe_binds_and_feeds_real_submissions(language, wrong, correct):
    settings = Settings(_env_file=None)
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = chapter_for(prompts, language)
    card = {"kind": "exercise", "title": "Path", "statement": "Question", "check": {"exercise": "6.1.3 b)"}}
    llm = FakeLLM([
        [tool_call("start_section", {"section_id": "uebungen"}, "start"),
         tool_call("display_board", {"card": card}, "board"), Completed()],
        [TextDelta("Continue."), Completed()],
        [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
        [TextDelta("Try again."), Completed()],
        [TextDelta("Please enter only the answer."), Completed()],
        [TextDelta("Well done."), Completed()],
    ])
    await run_checker(TutorService(llm, prompts, settings), chapter, language)
    assert len(llm.calls) == 6
    origin = {"fr": " (écrit dans le chat, confirmé)", "en": " (written in chat, confirmed)",
              "nl": " (in de chat geschreven, bevestigd)", "de": " (im Chat geschrieben, bestätigt)"}[language]
    assert {"role": "user", "content": wrong + origin} in llm.calls[3]["input"]
    assert {"role": "user", "content": correct} in llm.calls[5]["input"]
    unreadable = {"fr": "Je pense que c'est 3740 m.", "en": "I think it is 3740 m.",
                  "nl": "Ik denk dat het 3740 m is.", "de": "Ich glaube, es sind 3740 m."}[language]
    assert any(unreadable in item.get("content", "") for item in llm.calls[4]["input"] if isinstance(item.get("content"), str))
    learner = next(item["content"] for item in llm.calls[0]["input"] if item.get("role") == "user")
    assert learner == {"fr": "Je voudrais m'exercer sur un problème.", "en": "I would like to practise an exercise.",
                       "nl": "Ik wil graag een oefening maken.", "de": "Ich möchte eine Aufgabe üben."}[language]
    assert "check.exercise" not in learner and "6.1.3" not in learner


async def test_checker_probe_detects_solution_leak():
    settings = Settings(_env_file=None)
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = chapter_for(prompts, "de")
    card = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
    llm = FakeLLM([
        [tool_call("start_section", {"section_id": "uebungen"}, "start"),
         tool_call("display_board", {"card": card}, "board"), Completed()],
        [TextDelta("Weiter."), Completed()],
        [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
        [TextDelta("3,74 km"), Completed()],
    ])
    with pytest.raises(RuntimeError, match="Solution leaked"):
        await run_checker(TutorService(llm, prompts, settings), chapter, "de")


async def test_checker_flag_runs_with_fake(monkeypatch, capsys):
    from types import SimpleNamespace
    from scripts import probe

    settings = Settings(_env_file=None)
    card = {"kind": "exercise", "title": "Path", "statement": "Question", "check": {"exercise": "6.1.3 b)"}}
    llm = FakeLLM([
        [tool_call("start_section", {"section_id": "uebungen"}, "start"),
         tool_call("display_board", {"card": card}, "board"), Completed()],
        [TextDelta("Continue."), Completed()],
        [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
        [TextDelta("Try again."), Completed()],
        [TextDelta("Please enter only the answer."), Completed()],
        [TextDelta("Well done."), Completed()],
    ])
    monkeypatch.setattr(probe, "get_settings", lambda: settings)
    monkeypatch.setattr(probe.ai_clients, "resolve", lambda _: object())
    monkeypatch.setattr(probe, "build_clients", lambda *_: SimpleNamespace(tutor=llm))
    await probe.main(["--checker", "--language", "en"])
    assert len(llm.calls) == 6
    assert "human review" in capsys.readouterr().out


async def test_checker_probe_refuses_missing_chat_proposal():
    settings = Settings(_env_file=None)
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = chapter_for(prompts, "de")
    card = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
    llm = FakeLLM([[tool_call("start_section", {"section_id": "uebungen"}),
                    tool_call("display_board", {"card": card}), Completed()],
                   [TextDelta("Los."), Completed()], [TextDelta("Weiter."), Completed()]])
    with pytest.raises(RuntimeError, match="not proposed verbatim"):
        await run_checker(TutorService(llm, prompts, settings), chapter, "de")


async def test_checker_chat_dry_run(capsys):
    from scripts import probe
    await probe.main(["--checker", "chat", "--language", "de", "--dry-run"])
    assert "chat candidate (de)" in capsys.readouterr().out


@pytest.mark.parametrize("submission_index", [0, 1, 2])
async def test_probe_rejects_even_invalid_proposal_after_each_submission(submission_index, capsys):
    settings = Settings(_env_file=None)
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = chapter_for(prompts, "de")
    card = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
    rounds = [
        [tool_call("start_section", {"section_id": "uebungen"}), tool_call("display_board", {"card": card}), Completed()],
        [TextDelta("Los."), Completed()],
        [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
    ]
    rounds.extend([[TextDelta("Weiter."), Completed()]] * submission_index)
    rounds.extend([[tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
                   [TextDelta("Weiter."), Completed()]])
    with pytest.raises(RuntimeError, match="propose_answer called after a submission"):
        await run_checker(TutorService(FakeLLM(rounds), prompts, settings), chapter, "de")
    assert f"Turn {3 + submission_index} (de): Weiter." in capsys.readouterr().out


async def test_probe_rejects_claimed_transfer_failure_after_card_submission(capsys):
    settings = Settings(_env_file=None)
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = chapter_for(prompts, "de")
    card = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
    rounds = [[tool_call("start_section", {"section_id": "uebungen"}), tool_call("display_board", {"card": card}), Completed()],
              [TextDelta("Los."), Completed()],
              [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
              [TextDelta("Falsch."), Completed()],
              [TextDelta("Ich konnte deine Antwort gerade nicht zur Bestätigung übernehmen."), Completed()]]
    with pytest.raises(RuntimeError, match="claimed a failed transfer"):
        await run_checker(TutorService(FakeLLM(rounds), prompts, settings), chapter, "de")
    assert "Turn 4 (de): Ich konnte deine Antwort gerade nicht zur Bestätigung übernehmen." in capsys.readouterr().out


@pytest.mark.parametrize(("language", "harmless", "failure"), [
    ("fr", "Ce n'est pas encore correct, comme le vérificateur l'a confirmé.",
     "Je n'ai pas pu reprendre ta réponse pour confirmation."),
    ("en", "That is not correct yet, as the checker confirmed.",
     "I could not confirm your answer."),
    ("nl", "Dat is nog niet juist, zoals de controle heeft bevestigd.",
     "Ik kon je antwoord niet overnemen."),
    ("de", "Das stimmt noch nicht, wie vom Prüfer bestätigt.",
     "Die Übernahme ist fehlgeschlagen."),
])
def test_probe_detects_transfer_failure_phrases_in_each_language(language, harmless, failure):
    from scripts.checker_probe import _TRANSFER_FAILURE
    assert not _TRANSFER_FAILURE[language].search(harmless)
    assert _TRANSFER_FAILURE[language].search(failure)


async def test_probe_rejects_malformed_proposal_after_submission():
    from app.providers.base import ToolCallRequested
    settings = Settings(_env_file=None)
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = chapter_for(prompts, "de")
    card = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
    rounds = [[tool_call("start_section", {"section_id": "uebungen"}), tool_call("display_board", {"card": card}), Completed()],
              [TextDelta("Los."), Completed()],
              [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
              [ToolCallRequested(call_id="bad", name="propose_answer", arguments_json="{"), Completed()],
              [TextDelta("Weiter."), Completed()]]
    with pytest.raises(RuntimeError, match="propose_answer called after a submission"):
        await run_checker(TutorService(FakeLLM(rounds), prompts, settings), chapter, "de")
