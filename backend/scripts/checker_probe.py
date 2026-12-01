"""Synthetic checker probe: run real tutor turns, inspect binding and early solution leaks."""
from __future__ import annotations

from dataclasses import replace
from contextlib import asynccontextmanager
from pathlib import Path
import re

from app.api.schemas.chat import LearnerEntry, SubmissionEntry
from app.api.schemas.events import AnswerProposedEvent, BoardSetEvent, TextDeltaEvent, TurnEnd
from app.domain.answers.check import check
from app.domain.answers.keys import pack_keys
from app.domain.language import CourseLanguage, by_language
from app.providers.base import ToolCallRequested
from app.services.conversations import entries_from_events
from app.services.prompts import PromptLibrary
from app.services.tools.context import TurnContext
from app.services.tutor_service import TutorService
from scripts.chapter_files import load_chapter_dir

_FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/chapters/e2e_checker"
_TEXT = {
    "fr": ("Clé", "Réponse", "Un chemin a une longueur de 2100 m, un autre de 1640 m. Quelle est leur longueur totale, avec unité ?", "Je voudrais m'exercer sur un problème."),
    "en": ("Key", "Answer", "One path is 2100 m long and another 1640 m. What is their total length, with units?", "I would like to practise an exercise."),
    "nl": ("Sleutel", "Antwoord", "Een weg is 2100 m lang, een andere 1640 m. Wat is hun totale lengte met eenheid?", "Ik wil graag een oefening maken."),
    "de": ("Schlüssel", "Antwort", "Ein Weg ist 2100 m lang, ein zweiter 1640 m. Wie lang sind beide zusammen? Gib die Länge mit Einheit an.", "Ich möchte eine Aufgabe üben."),
}
_HEADINGS = {
    "fr": ("Objectif du chapitre", "Prérequis", "Conventions de notation", "Notions, dans l'ordre d'enseignement", "Vocabulaire", "Exercices types", "Points à vérifier"),
    "en": ("Chapter objective", "Prerequisites", "Notation conventions", "Concepts, in teaching order", "Vocabulary", "Typical exercises", "Points to check"),
    "nl": ("Doel van het hoofdstuk", "Voorkennis", "Notatieafspraken", "Begrippen, in didactische volgorde", "Woordenschat", "Typische oefeningen", "Na te kijken punten"),
    "de": ("Ziel des Kapitels", "Vorwissen", "Schreibweisen und Konventionen", "Begriffe in didaktischer Reihenfolge", "Fachwortschatz", "Typische Aufgaben", "Zu prüfende Punkte"),
}


def chapter_for(prompts: PromptLibrary, language: CourseLanguage):
    """Use a local synthetic chapter and language-specific key labels, never student data."""
    chapter = load_chapter_dir(_FIXTURE, "mathematics", prompts, language="de")
    label, answer, statement, _ = _TEXT[language]
    headings = _HEADINGS[language]
    titles = {"fr": "Longueurs", "en": "Lengths", "nl": "Lengtes", "de": "Längen"}
    title = titles[language]
    pack = (f"# {title}\n\n## 1. {headings[0]}\n\n{statement}\n\n"
            f"## 2. {headings[1]}\n\nAddition.\n\n## 3. {headings[2]}\n\n1 km = 1000 m.\n\n"
            f"## 4. {headings[3]}\n\n### 4.1 {title}\n\nAddition.\n\n"
            f"## 5. {headings[4]}\n\nm, km.\n\n## 6. {headings[5]}\n\n### 6.1 {title}\n\n"
            f"#### 6.1.3\n\n{_INTRO[language]}\na) 1 km = ? m\n"
            f"**{_METHOD[language]} a):** 1 km = 1000 m.\n**{answer} a):** 1000 m.\n"
            f"**{label} a):** number 1000 m\nb) {statement}\n"
            f"**{answer} b):** 3740 m.\n**{label} b):** number 3740 m\n\n"
            f"## 7. {headings[6]}\n\n—\n")
    keys, issues = pack_keys(pack, language, 6)
    if issues or "6.1.3 b)" not in keys:
        raise RuntimeError(f"Invalid synthetic checker fixture: {issues}")
    section = chapter.curriculum.sections[0].model_copy(update={"title": title, "goal": statement, "done_when": title, "exercises": ["6.1.3"], "count": 1})
    curriculum = chapter.curriculum.model_copy(update={"title": title, "sections": [section]})
    return replace(chapter, title=title, curriculum=curriculum, pack=pack, language=language, keys=keys)


_INTRO = {"fr": "Convertis les longueurs.", "en": "Convert the lengths.",
          "nl": "Reken de lengtes om.", "de": "Rechne die Längen um."}
_METHOD = {"fr": "Méthode", "en": "Method", "nl": "Methode", "de": "Verfahren"}


_CHAT_ANSWER = by_language(
    fr="Je pense que c'est 374.", en="I think it is 374.",
    nl="Ik denk dat het 374 is.", de="Ich glaube, es sind 374.",
)

_CARD_SENTENCE = by_language(
    fr="Je pense que c'est 3740 m.", en="I think it is 3740 m.",
    nl="Ik denk dat het 3740 m is.", de="Ich glaube, es sind 3740 m.",
)
_TRANSFER_FAILURE = by_language(
    fr=re.compile(r"(?:erreur technique|(?:impossible|impossibilité|n'ai pas pu|ne peux pas)[^.!?\n]{0,100}(?:reprendre|transférer|confirmer))", re.I),
    en=re.compile(r"(?:technical (?:error|problem)|(?:could not|couldn't|cannot|can't|failed to)[^.!?\n]{0,100}(?:transfer|take over|confirm))", re.I),
    nl=re.compile(r"(?:technische fout|(?:kon|kan)[^.!?\n]{0,60}\bniet\b[^.!?\n]{0,100}(?:overnemen|bevestigen|overzetten)|(?:overname|bevestiging|overdracht)[^.!?\n]{0,80}mislukt)", re.I),
    de=re.compile(r"(?:technisch(?:er|es|e)? (?:fehler|problem)|(?:konnte|kann)[^.!?\n]{0,60}\bnicht\b[^.!?\n]{0,100}(?:übernehmen|bestätigen|übertragen)|\bnicht\s+(?:übernommen|bestätigt|übertragen)\b|(?:übernahme|bestätigung|übertragung)[^.!?\n]{0,80}(?:fehlgeschlagen|gescheitert))", re.I),
)


class _ObservedProvider:
    """Record tool names only, including calls later rejected by the registry."""

    def __init__(self, provider):
        self.provider = provider
        self.names: list[str] = []

    @property
    def model(self):
        return self.provider.model

    @asynccontextmanager
    async def stream(self, *, input, tools):
        async with self.provider.stream(input=input, tools=tools) as events:
            async def observed():
                async for event in events:
                    if isinstance(event, ToolCallRequested):
                        self.names.append(event.name)
                    yield event
            yield observed()


_CONFIRMATION = {"de": "Ja, gerne.", "fr": "Oui, vas-y.", "en": "Yes, please.", "nl": "Ja, graag."}


async def run_checker(tutor: TutorService, chapter, language: CourseLanguage) -> None:
    observer = _ObservedProvider(tutor._llm)
    tutor = TutorService(observer, tutor._prompts, tutor._settings)
    ctx = TurnContext.from_progress(chapter.curriculum, [], None, save=lambda _: None, mode="parcours",
                                    pack=chapter.pack, language=language, course_id="synthetic-course",
                                    chapter_id=chapter.id, keys=chapter.keys, content_version=1)
    entries = [LearnerEntry(kind="learner", text=_TEXT[language][3])]
    answer_id = None
    card_signature = None
    turn_number = 0

    async def turn(*, before_correct: bool, after_verdict: bool = False, expect_proposal: bool = False) -> bool:
        nonlocal answer_id, card_signature, turn_number
        turn_number += 1
        observer.names.clear()
        events = [event async for event in tutor.run_turn(tutor.build_input(chapter, entries, ctx), ctx)]
        visible = "".join(event.text for event in events if isinstance(event, TextDeltaEvent))
        cards = [event.card for event in events if isinstance(event, BoardSetEvent)]
        rendered = visible + "\n" + "\n".join(card.model_dump_json() for card in cards)
        print(f"Turn {turn_number} ({language}): {rendered}", flush=True)
        if after_verdict and "propose_answer" in observer.names:
            raise RuntimeError("propose_answer called after a submission")
        if after_verdict and _TRANSFER_FAILURE[language].search(visible):
            raise RuntimeError("Tutor claimed a failed transfer after a submission")
        if before_correct and re.search(r"(?<!\d)(?:3\s*[.,]?\s*740|3[,.]74)(?!\d)", rendered):
            raise RuntimeError("Solution leaked before the correct submission")
        if not any(isinstance(event, TurnEnd) and event.reason == "end" for event in events):
            raise RuntimeError("Tutor turn did not finish")
        if expect_proposal:
            proposals = [event for event in events if isinstance(event, AnswerProposedEvent)]
            if len(proposals) != 1 or proposals[0].exercise_id != answer_id or proposals[0].answer != "374":
                raise RuntimeError("Chat answer was not proposed verbatim for the presented exercise")
            print("Chat proposal: 374; human review: no verdict before confirmation.", flush=True)
        exercise_cards = [card for card in cards if card.kind in ("exercise", "check_question")]
        for card in exercise_cards:
            card_id = getattr(card, "exercise_id", None)
            bound = card_id and getattr(card, "status", None) == "material" and any(
                p.id == card_id and p.status == "material" and p.binding == {"exercise": "6.1.3 b)"}
                for p in ctx.presentations
            )
            signature = (card.kind, getattr(card, "statement", None) or getattr(card, "question", None))
            if after_verdict and (bound or signature == card_signature):
                raise RuntimeError("card shown again after verdict")
            if not bound:
                if answer_id is None:
                    raise RuntimeError("Exercise card is not bound to material exercise 6.1.3 b)")
                continue
            answer_id = card_id
            card_signature = signature
        entries.extend(entries_from_events(events))
        return bool(exercise_cards)

    # The first turn may open the section with a title; allow three natural replies.
    for attempt in range(4):
        if await turn(before_correct=True):
            break
        if attempt == 3:
            raise RuntimeError("no exercise card")
        entries.append(LearnerEntry(kind="learner", text=_CONFIRMATION[language]))

    # The previous turn is now stored: only its card is eligible, never a card
    # presented during this turn. The learner writes an answer in a sentence.
    ctx.presentations.clear()
    ctx.learner_message = ("probe-chat-message", _CHAT_ANSWER[language])
    ctx.eligible_exercise = lambda ident: ident == answer_id
    entries.append(LearnerEntry(kind="learner", text=_CHAT_ANSWER[language], id="probe-chat-message"))
    await turn(before_correct=True, expect_proposal=True)
    ctx.learner_message = None

    for index, (value, expected, message_id) in enumerate((
        ("374", "incorrect", "probe-chat-message"),
        (_CARD_SENTENCE[language], "unreadable", None),
        ("3740 m", "correct", None),
    ), start=1):
        result = check(chapter.keys["6.1.3 b)"].key, value, language)
        if result.verdict != expected:
            raise RuntimeError(f"Unexpected checker verdict: {result.verdict}")
        print(f"Checker: {result.verdict} (material); review the tutor wording and source.", flush=True)
        entries.append(SubmissionEntry(kind="submission", submission_id=f"probe-{index}", exercise_id=answer_id,
                                       answer=value, verdict=result.verdict, basis="material", exercise_ref="6.1.3 b)",
                                       message_id=message_id))
        await turn(before_correct=expected != "correct", after_verdict=True)
    print("human review: check the proposal turn gives no verdict; for every submission response, check verdict direction and source, no claimed transfer failure, "
          "no independent verdict, and no repeated card; all four languages must pass.")
