"""Opt-in paid probe through the real tutor pipeline, on the synthetic E2E chapter.

Run: backend/.venv/bin/python evals/check_exercise.py --run
Without --run or OPENAI_API_KEY this script does not contact a provider.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


async def run(key: str) -> int:
    from app.api.schemas.chat import LearnerEntry, SubmissionEntry
    from app.api.schemas.events import BoardSetEvent, TextDeltaEvent, TurnEnd
    from app.config import Settings
    from app.domain.ai_config import Connection, RoleConfig
    from app.domain.answers.check import check
    from app.domain.answers.keys import pack_keys
    from app.providers.hub import _role_client
    from app.services.conversations import entries_from_events
    from app.services.prompts import PromptLibrary
    from app.services.tools.context import TurnContext
    from app.services.tutor_service import TutorService
    from scripts.chapter_files import load_chapter_dir

    settings = Settings(_env_file=None, openai_api_key=key, prompts_dir=ROOT / "backend/prompts")
    prompts = PromptLibrary(settings.prompts_dir)
    chapter = load_chapter_dir(ROOT / "backend/tests/fixtures/chapters/e2e_checker", "mathematics", prompts, language="de")
    section = chapter.curriculum.sections[0].model_copy(update={
        "goal": "Längen addieren und Einheiten umrechnen.", "exercises": ["6.1.1"],
        "count": 1, "done_when": "Eine Aufgabe bearbeitet.",
    })
    chapter = replace(chapter, curriculum=chapter.curriculum.model_copy(update={"sections": [section]}))
    keys, issues = pack_keys(chapter.pack, "de", 6)
    if issues:
        raise RuntimeError(f"Invalid synthetic fixture: {issues}")
    ctx = TurnContext.from_progress(chapter.curriculum, [], None, save=lambda _: None, mode="parcours",
                                    pack=chapter.pack, language="de", course_id="synthetic-course",
                                    chapter_id=chapter.id, keys=keys, content_version=1)
    connection = Connection(settings.openai_base_url, key, settings.ai_api_style, settings.ai_structured_outputs)
    role = RoleConfig("tutor", settings.openai_model, None, connection)
    tutor = TutorService(_role_client(role, settings.request_timeout_s), prompts, settings)
    entries = []
    answer_id = None
    for index, text in enumerate(("Ich möchte eine Aufgabe üben.", None, None)):
        if text is not None:
            entries.append(LearnerEntry(kind="learner", text=text))
        else:
            value = "374" if index == 1 else "3740 m"
            result = check(keys["6.1.1"].key, value, "de")
            print(f"Checker: {result.verdict} (material); review the tutor wording and source.", flush=True)
            entries.append(SubmissionEntry(kind="submission", submission_id=f"probe-{index}", exercise_id=answer_id,
                                           answer=value, verdict=result.verdict, basis="material", exercise_ref="6.1.1"))
        events = [event async for event in tutor.run_turn(tutor.build_input(chapter, entries, ctx), ctx)]
        visible = "".join(event.text for event in events if isinstance(event, TextDeltaEvent))
        boards = [event.card for event in events if isinstance(event, BoardSetEvent)]
        rendered = visible + "\n" + "\n".join(card.model_dump_json() for card in boards)
        print(f"Turn {index + 1}: {rendered}", flush=True)
        if index < 2 and re.search(r"(?<!\d)(?:3\s*[.,]?\s*740|3[,.]74)(?!\d)", rendered):
            raise RuntimeError("Solution leaked before the correct submission")
        if not any(isinstance(event, TurnEnd) and event.reason == "end" for event in events):
            raise RuntimeError("Tutor turn did not finish")
        if index == 0:
            bound = [card for card in boards if getattr(card, "exercise_id", None) and getattr(card, "status", None) == "material"]
            if not bound or not any(p.binding == {"exercise": "6.1.1"} for p in ctx.presentations):
                raise RuntimeError("Model did not show the bound material exercise")
            answer_id = bound[0].exercise_id
        entries.extend(entries_from_events(events))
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
