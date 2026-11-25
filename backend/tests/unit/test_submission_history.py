"""Submission entries are rendered in the course language and never expose a key."""
import pytest

from app.api.schemas.chat import SubmissionEntry
from app.services.history import submission_text, to_provider_input
from tests.fixtures.curricula import ctx_for


@pytest.mark.parametrize("language,expected", [
    ("fr", "Réponse à 6.1.1 : « 374 » — Vérificateur : correct ; source : solution du matériel."),
    ("en", "Answer to 6.1.1: “374” — Checker: correct; basis: material solution."),
    ("nl", "Antwoord bij 6.1.1: ‘374’ — Controle: juist; bron: oplossing in het materiaal."),
    ("de", "Antwort zu 6.1.1: „374“ — Prüfer: richtig; Grundlage: Lösung im Material."),
])
def test_submission_history_by_course_language(language, expected):
    entry = SubmissionEntry(submission_id="a" * 32, exercise_id="b" * 32, answer="374",
                            verdict="correct", basis="material", exercise_ref="6.1.1")
    ctx = ctx_for(language=language)
    assert submission_text(entry, language) == expected
    assert to_provider_input([entry], 1000, ctx) == [{"role": "user", "content": expected}]
    assert "Schlüssel" not in expected and "Key:" not in expected


@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
@pytest.mark.parametrize("verdict", ["correct", "incorrect", "unreadable", "precision", "unit_differs",
                                     "form_differs", "form_unchecked", "undecided"])
@pytest.mark.parametrize("basis", ["material", "computed", "both"])
def test_all_verdicts_and_bases_have_a_course_language_rendering(language, verdict, basis):
    entry = SubmissionEntry(submission_id="a" * 32, exercise_id="b" * 32, answer="x",
                            verdict=verdict, basis=basis)
    assert "x" in submission_text(entry, language)
