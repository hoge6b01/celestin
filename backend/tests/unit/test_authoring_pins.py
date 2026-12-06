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
