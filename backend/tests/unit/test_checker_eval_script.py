"""The opt-in model probe uses the production turn loop and stays offline under test."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.providers.base import Completed, TextDelta
from tests.conftest import tool_call
from tests.fixtures.fake_llm import FakeLLM


@pytest.fixture(autouse=True)
def deterministic_card_and_inline_tools(monkeypatch):
    monkeypatch.setattr(importlib.import_module("app.services.tools.bind"), "uuid4",
                        lambda: SimpleNamespace(hex="a" * 32))

    async def inline(fn, *args):
        return fn(*args)

    monkeypatch.setattr("app.services.tutor_service.asyncio.to_thread", inline)


def module():
    path = Path(__file__).resolve().parents[3] / "evals/check_exercise.py"
    spec = importlib.util.spec_from_file_location("checker_eval", path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def fake(after_wrong: str) -> FakeLLM:
    card = {"kind": "exercise", "title": "Weg", "statement": "Aufgabe", "check": {"exercise": "6.1.3 b)"}}
    return FakeLLM([
        [tool_call("start_section", {"section_id": "uebungen"}, "start"),
         tool_call("display_board", {"card": card}, "card"), Completed()],
        [TextDelta("Versuche es selbst."), Completed()],
        [tool_call("propose_answer", {"exercise_id": "a" * 32, "answer": "374"}), Completed()],
        [TextDelta(after_wrong), Completed()],
        [TextDelta("Gib bitte nur die Antwort ein."), Completed()],
        [TextDelta("Gut gemacht."), Completed()],
    ])


async def test_probe_uses_real_turns_and_checker(monkeypatch):
    llm = fake("Schau noch einmal auf die Einheit.")
    monkeypatch.setattr("app.providers.hub._role_client", lambda *a, **kw: llm)
    assert await module().run("not-a-real-key") == 0
    assert len(llm.calls) == 6
    assert {"role": "user", "content": "Antwort zu 6.1.3 b): „374“ — Prüfer: falsch; Grundlage: Lösung im Material. (im Chat geschrieben, bestätigt)"} in llm.calls[3]["input"]
    assert {"role": "user", "content": "Antwort zu 6.1.3 b): „3740 m“ — Prüfer: richtig; Grundlage: Lösung im Material."} in llm.calls[5]["input"]
    learner = next(item["content"] for item in llm.calls[0]["input"] if item.get("role") == "user")
    assert learner == "Ich möchte eine Aufgabe üben."
    assert "check.exercise" not in learner and "6.1.3" not in learner


async def test_probe_fails_on_leak_before_correct_answer(monkeypatch):
    llm = fake("Die Lösung ist 3,74 km.")
    monkeypatch.setattr("app.providers.hub._role_client", lambda *a, **kw: llm)
    with pytest.raises(RuntimeError, match="Solution leaked"):
        await module().run("not-a-real-key")


async def test_probe_uses_environment_configuration(monkeypatch):
    llm = fake("Weiter so.")
    captured = []
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("AI_API_STYLE", "chat")
    monkeypatch.setenv("AI_STRUCTURED_OUTPUTS", "json")
    monkeypatch.setenv("OPENAI_MODEL", "custom-model")
    monkeypatch.setattr("app.providers.hub._role_client", lambda role, timeout: captured.append(role) or llm)
    assert await module().run("test-key") == 0
    role = captured[0]
    assert (role.model, role.connection.base_url, role.connection.api_style, role.connection.structured) == (
        "custom-model", "https://example.test/v1", "chat", "json"
    )
