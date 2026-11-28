"""Opt-in paid probe through the real tutor pipeline, on the synthetic E2E chapter.

Run: backend/.venv/bin/python evals/check_exercise.py --run
Without --run or OPENAI_API_KEY this script does not contact a provider.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


async def run(key: str) -> int:
    from app.config import Settings
    from app.domain.ai_config import Connection, RoleConfig
    from app.domain.answers.keys import pack_keys
    from app.providers.hub import _role_client
    from app.services.prompts import PromptLibrary
    from app.services.tutor_service import TutorService
    from scripts.chapter_files import load_chapter_dir
    from scripts.checker_probe import run_checker

    settings = Settings(_env_file=None, openai_api_key=key, prompts_dir=ROOT / "backend/prompts")
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = load_chapter_dir(ROOT / "backend/tests/fixtures/chapters/e2e_checker", "mathematics", prompts, language="de")
    section = chapter.curriculum.sections[0].model_copy(update={
        "goal": "Längen addieren und Einheiten umrechnen.", "exercises": ["6.1.3"],
        "count": 1, "done_when": "Eine Aufgabe bearbeitet.",
    })
    chapter = replace(chapter, curriculum=chapter.curriculum.model_copy(update={"sections": [section]}))
    keys, issues = pack_keys(chapter.pack, "de", 6)
    if issues:
        raise RuntimeError(f"Invalid synthetic fixture: {issues}")
    chapter = replace(chapter, keys=keys)
    connection = Connection(settings.openai_base_url, key, settings.ai_api_style, settings.ai_structured_outputs)
    role = RoleConfig("tutor", settings.openai_model, None, connection)
    tutor = TutorService(_role_client(role, settings.request_timeout_s), prompts, settings)
    await run_checker(tutor, chapter, "de")
    return 0


def main() -> int:
    key = os.environ.get("OPENAI_API_KEY")
    if "--run" not in sys.argv or not key:
        print("Skipped: pass --run and set OPENAI_API_KEY to make paid model calls.")
        return 0
    print("Paid OpenAI calls requested for synthetic checker scenario.", flush=True)
    return asyncio.run(run(key))


if __name__ == "__main__":
    sys.exit(main())
