"""Wire-level and scenario checks for the synthetic provider."""
import json
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from tests.stub_provider.server import app, select


def test_synthetic_chapter_has_both_keys_and_required_verdicts():
    from app.config import Settings
    from app.domain.answers.check import check
    from app.domain.answers.keys import pack_keys
    from app.services.prompts import PromptLibrary
    from scripts.chapter_files import load_chapter_files

    directory = Path(__file__).parents[1] / "fixtures/chapters/e2e_checker"
    settings = Settings(_env_file=None)
    content = load_chapter_files(directory, "mathematics", PromptLibrary(settings.prompts_dir), language="de")
    assert content.curriculum.sections[0].exercises == ["6.1.1", "6.1.2", "6.1.3"]
    keys, issues = pack_keys(content.pack, "de", 6)
    assert not issues and set(keys) == {"6.1.1", "6.1.2", "6.1.3 a)", "6.1.3 b)"}
    from app.domain.answers.keys import exercise_statement
    assert exercise_statement(content.pack, "6.1.1", "de") == (
        "Ein Weg ist 2100 m lang, ein zweiter 1640 m. Wie lang sind beide zusammen? Gib die Länge mit Einheit an.")
    assert exercise_statement(content.pack, "6.1.2", "de") == "Welche Zahl ist gerade? (A) 5, (B) 8, (C) 9"
    assert exercise_statement(content.pack, "6.1.3 a)", "de") == "Rechne die Längen um.\na) Wie viele Meter sind 1 km?"
    statement = exercise_statement(content.pack, "6.1.3 b)", "de")
    assert statement == ("Rechne die Längen um.\nb) Ein Weg ist 2100 m lang, ein zweiter 1640 m. "
                         "Wie lang sind beide zusammen? Gib die Länge mit Einheit an.")
    assert "1000 m" not in statement and "3740 m" not in statement
    assert [check(keys["6.1.1"].key, answer, "de").verdict
            for answer in ("374", "3740", "3740 m", "3,74 km")] == [
                "incorrect", "unit_differs", "correct", "correct"]


def test_opening_and_tool_round():
    tools = [{"type": "function", "function": {"name": "start_section"}}]
    assert select([{"role": "user", "content": "Aufgabe"}], tools) == ("start_section", {"section_id": "uebungen"})
    assert select([{"role": "tool", "content": "ok"}], tools) is None
    assert select([{"role": "assistant", "tool_calls": [{"function": {"name": "start_section"}}]},
                   {"role": "user", "content": "Kein Abschnitt in Arbeit."}], tools) == (
                       "start_section", {"section_id": "uebungen"})


async def test_fragment_is_openai_stream_with_bound_exercise():
    messages = [{"role": "assistant", "tool_calls": [{"function": {"name": "start_section"}}]},
                {"role": "user", "content": "Aufgabe"}, {"role": "user", "content": "state"}]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", json={"messages": messages, "stream": True})
    frames = [line.removeprefix("data: ") for line in response.text.splitlines() if line.startswith("data: ")]
    assert frames[-1] == "[DONE]"
    call = json.loads(frames[0])["choices"][0]["delta"]["tool_calls"][0]["function"]
    assert call["name"] == "display_board"
    assert json.loads(call["arguments"])["card"]["check"] == {"exercise": "6.1.1"}
    assert json.loads(frames[-2])["choices"][0]["finish_reason"] == "tool_calls"
