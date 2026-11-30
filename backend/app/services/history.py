"""Transcript to provider input (design 3.4) and the trimming policy (design 7)."""

from __future__ import annotations

import json
import logging
from typing import Any

from app.api.schemas.chat import Entry, LearnerEntry, SubmissionEntry, ToolEntry, TutorEntry
from app.domain.board import clean_card
from app.domain.language import DEFAULT_COURSE_LANGUAGE, CourseLanguage, by_language
from app.services.tools import registry
from app.services.tools.context import TurnContext

log = logging.getLogger(__name__)

# French prose runs a little under 3.2 characters per token, English a little over 4. The
# budget is an order-of-magnitude guard, not a hard limit, so a tokenizer would be overkill;
# the ratio only has to keep English from being trimmed as if it were French.
# Dutch and German: an estimate between the two (long compounds tokenise worse than English); to check against
# `ai_usage`.
CHARS_PER_TOKEN = by_language(fr=3.2, en=4.0, nl=3.4, de=3.4)

_SUBMISSION = by_language(
    fr="Réponse à {ref} : « {answer} » — Vérificateur : {verdict} ; source : {basis}.",
    en="Answer to {ref}: “{answer}” — Checker: {verdict}; basis: {basis}.",
    nl="Antwoord bij {ref}: ‘{answer}’ — Controle: {verdict}; bron: {basis}.",
    de="Antwort zu {ref}: „{answer}“ — Prüfer: {verdict}; Grundlage: {basis}.",
)
_CHAT_ORIGIN = by_language(
    fr=" (écrit dans le chat, confirmé)", en=" (written in chat, confirmed)",
    nl=" (in de chat geschreven, bevestigd)", de=" (im Chat geschrieben, bestätigt)",
)
_SUBMISSION_REF = by_language(fr="cet exercice", en="this exercise", nl="deze opgave", de="dieser Aufgabe")
_VERDICT = by_language(
    fr={"correct": "correct", "incorrect": "incorrect", "unreadable": "illisible", "precision": "valeur correcte, précision insuffisante",
        "unit_differs": "unité différente", "form_differs": "valeur correcte, forme différente", "form_unchecked": "valeur correcte, forme non vérifiée", "undecided": "indécidable"},
    en={"correct": "correct", "incorrect": "incorrect", "unreadable": "unreadable", "precision": "value correct, insufficient precision",
        "unit_differs": "different unit", "form_differs": "value correct, different form", "form_unchecked": "value correct, form unchecked", "undecided": "undecided"},
    nl={"correct": "juist", "incorrect": "onjuist", "unreadable": "onleesbaar", "precision": "waarde juist, onvoldoende nauwkeurig",
        "unit_differs": "andere eenheid", "form_differs": "waarde juist, andere vorm", "form_unchecked": "waarde juist, vorm niet gecontroleerd", "undecided": "onbeslist"},
    de={"correct": "richtig", "incorrect": "falsch", "unreadable": "nicht lesbar", "precision": "Wert richtig, nicht genau genug",
        "unit_differs": "andere Einheit", "form_differs": "Wert richtig, andere Form", "form_unchecked": "Wert richtig, Form nicht geprüft", "undecided": "nicht entscheidbar"},
)
_BASIS = by_language(
    fr={"material": "solution du matériel", "computed": "recalcul", "both": "matériel et recalcul"},
    en={"material": "material solution", "computed": "recomputed", "both": "material and recomputation"},
    nl={"material": "oplossing in het materiaal", "computed": "opnieuw berekend", "both": "materiaal en berekening"},
    de={"material": "Lösung im Material", "computed": "nachgerechnet", "both": "Material und Nachrechnung"},
)


def submission_text(entry: SubmissionEntry, language: CourseLanguage) -> str:
    text = _SUBMISSION[language].format(ref=entry.exercise_ref or _SUBMISSION_REF[language], answer=entry.answer,
                                        verdict=_VERDICT[language][entry.verdict], basis=_BASIS[language][entry.basis])
    return text + _CHAT_ORIGIN[language] if entry.message_id is not None else text


def estimate_tokens(entries: list[Entry], language: CourseLanguage = DEFAULT_COURSE_LANGUAGE) -> int:
    chars = 0
    for entry in entries:
        if isinstance(entry, ToolEntry):
            chars += len(entry.name) + len(json.dumps(entry.arguments, ensure_ascii=False))
        elif isinstance(entry, SubmissionEntry):
            chars += len(submission_text(entry, language))
        else:
            chars += len(entry.text)
    return int(chars / CHARS_PER_TOKEN[language])


def _split_turns(entries: list[Entry]) -> list[list[Entry]]:
    """A turn starts at a learner message. Anything before the first one — the
    opening turn — forms its own group so a tool entry is never orphaned."""
    turns: list[list[Entry]] = []
    for entry in entries:
        if isinstance(entry, (LearnerEntry, SubmissionEntry)) or not turns:
            turns.append([entry])
        else:
            turns[-1].append(entry)
    return turns


def _latest_start(entries: list[Entry]) -> ToolEntry | None:
    for entry in reversed(entries):
        if isinstance(entry, ToolEntry) and entry.ok and entry.name == "start_section":
            return entry
    return None


def trim(
    entries: list[Entry],
    token_budget: int,
    language: CourseLanguage = DEFAULT_COURSE_LANGUAGE,
    keep_brief: bool = False,
) -> list[Entry]:
    """Drop whole turns oldest-first. The most recent turn always survives.

    `keep_brief` is the parcours (spec 018 D10): a séance is one section's work and
    outlives a reload, so a long one would otherwise lose the call whose replayed output
    is the section's brief (its beats, its end criterion, the reprise note) long before
    the row rolls over. The latest ok `start_section` among the dropped turns is then
    carried at the head of what is kept, unless what is kept already holds one; the
    total stays within the budget plus that one call."""
    turns = _split_turns(entries)
    costs = [estimate_tokens(turn, language) for turn in turns]
    total = sum(costs)
    dropped: list[Entry] = []
    while len(turns) > 1 and total > token_budget:
        oldest = turns.pop(0)
        total -= costs.pop(0)
        dropped.extend(oldest)
        log.info("history_trimmed", extra={"dropped_entries": len(oldest)})
    kept = [entry for turn in turns for entry in turn]
    if keep_brief and dropped and _latest_start(kept) is None:
        brief = _latest_start(dropped)
        if brief is not None:
            log.info("history_brief_kept", extra={"kept_entries": len(kept)})
            kept = [brief, *kept]
    return kept


def to_provider_input(
    entries: list[Entry], token_budget: int, ctx: TurnContext
) -> list[dict[str, Any]]:
    """Map the transcript onto provider items.

    Call ids are synthesized from the entry index (design 10.4): they only need to
    be consistent within one request, and keeping them out of the DTO keeps the
    transcript provider-neutral.

    A replayed section tool answers with its brief again (design 3.8), so the model
    keeps the beats in front of it on every later turn; in the parcours the trim keeps
    that call even when it drops the turn it was made in (spec 018 D10).
    """
    items: list[dict[str, Any]] = []
    kept = trim(entries, token_budget, ctx.language, keep_brief=ctx.mode == "parcours")
    for index, entry in enumerate(kept):
        if isinstance(entry, LearnerEntry):
            items.append({"role": "user", "content": entry.text})
        elif isinstance(entry, SubmissionEntry):
            items.append({"role": "user", "content": submission_text(entry, ctx.language)})
        elif isinstance(entry, TutorEntry):
            if entry.text:
                items.append({"role": "assistant", "content": entry.text})
        else:
            call_id = f"call_{index}"
            arguments = entry.arguments
            if entry.name == "display_board" and isinstance(arguments.get("card"), dict):
                arguments = {**arguments, "card": clean_card(arguments["card"])}
            # A function_call is never emitted without its output: the model would
            # reject an unanswered call on the next turn.
            items.append(
                {
                    "type": "function_call",
                    "call_id": call_id,
                    "name": entry.name,
                    "arguments": json.dumps(arguments, ensure_ascii=False),
                }
            )
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": json.dumps(
                        registry.replay_output(entry, ctx)
                        if entry.ok
                        else {"ok": False, "error": entry.error},
                        ensure_ascii=False,
                    ),
                }
            )
    return items
