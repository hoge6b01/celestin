"""Pin the authoring pack instructions and templates, which form a cached prefix."""
import hashlib
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
PIN = BACKEND / "tests/fixtures/authoring_pack_sha.json"


def test_authoring_pack_prefix_files_are_byte_stable():
    paths = sorted((BACKEND / "prompts/authoring").glob("pack.*.md"))
    paths += sorted((BACKEND / "prompts/templates").glob("*.pack.*.md"))
    actual = {str(path.relative_to(BACKEND / "prompts")): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    assert actual == json.loads(PIN.read_text(encoding="utf-8"))
