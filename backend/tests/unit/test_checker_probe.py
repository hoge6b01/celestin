"""Checker probes run through the real turn loop with a fake model in every language."""
import pytest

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
        [TextDelta("Try again."), Completed()],
        [TextDelta("Well done."), Completed()],
    ])
    await run_checker(TutorService(llm, prompts, settings), chapter, language)
    assert len(llm.calls) == 4
    assert {"role": "user", "content": wrong} in llm.calls[2]["input"]
    assert {"role": "user", "content": correct} in llm.calls[3]["input"]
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
        [TextDelta("Try again."), Completed()],
        [TextDelta("Well done."), Completed()],
    ])
    monkeypatch.setattr(probe, "get_settings", lambda: settings)
    monkeypatch.setattr(probe.ai_clients, "resolve", lambda _: object())
    monkeypatch.setattr(probe, "build_clients", lambda *_: SimpleNamespace(tutor=llm))
    await probe.main(["--checker", "--language", "en"])
    assert len(llm.calls) == 4
    assert "human review" in capsys.readouterr().out
