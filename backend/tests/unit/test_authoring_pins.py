"""Pin the authoring pack instructions and templates, which form a cached prefix."""
import hashlib
import json
from pathlib import Path
import pytest

BACKEND = Path(__file__).resolve().parents[2]
PIN = BACKEND / "tests/fixtures/authoring_pack_sha.json"


def test_authoring_pack_prefix_files_are_byte_stable():
    paths = sorted((BACKEND / "prompts/authoring").glob("pack.*.md"))
    paths += sorted((BACKEND / "prompts/templates").glob("*.pack.*.md"))
    actual = {str(path.relative_to(BACKEND / "prompts")): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    assert actual == json.loads(PIN.read_text(encoding="utf-8"))


@pytest.mark.parametrize("subject", ["general", "languages", "mathematics", "sciences"])
@pytest.mark.parametrize("language,example", [
    ("fr", "**Clé a):** word instant / instants"), ("en", "**Key a):** word instant / instants"),
    ("nl", "**Sleutel a):** word tijdstip / tijdstippen"), ("de", "**Schlüssel a):** word Zeitpunkt / Zeitpunkte"),
])
def test_pack_templates_explain_word_variants_and_labelled_choices(subject, language, example):
    text = (BACKEND / "prompts/templates" / f"{subject}.pack.{language}.md").read_text(encoding="utf-8")
    assert example in text and "(A), (B)" in text
    assert " / " in text or "« / »" in text


@pytest.mark.parametrize("subject", ["general", "languages", "mathematics", "sciences"])
@pytest.mark.parametrize("language,phrases", [
    ("de", ("genau einen Wert", "nur bei\nword", "mehrere richtige Antworten", "unvollständig", "word ohne Rest / 0 / Rest 0", "word richtig / stimmt")),
    ("en", ("exactly one value", "only with word", "several correct answers", "incomplete", "word no remainder / 0 / remainder 0", "word correct / right")),
    ("fr", ("une seule valeur", "réservé à word", "plusieurs réponses justes", "incomplète", "word sans reste / 0 / reste 0", "word correct / juste")),
    ("nl", ("precies één waarde", "alleen bij\nword", "meerdere juiste antwoorden", "onvolledig", "word zonder rest / 0 / rest 0", "word juist / klopt")),
])
def test_pack_templates_cover_open_answers_and_word_equivalents(subject, language, phrases):
    text = (BACKEND / "prompts/templates" / f"{subject}.pack.{language}.md").read_text(encoding="utf-8")
    assert all(phrase in text for phrase in phrases)
