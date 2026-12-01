"""Offer a learner's own words for confirmation, never check an answer."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.domain.errors import ToolValidationError
from app.domain.language import by_language
from app.domain.marker import Marker
from app.services.tools.context import Shown, StoredView, TurnContext
from app.api.schemas.chat import ToolEntry


class ProposeAnswerArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    exercise_id: Annotated[str, Field(min_length=1, max_length=64)]
    answer: Annotated[str, Field(min_length=1, max_length=200)]


@dataclass(frozen=True)
class _Words:
    no_message: str
    not_found: str
    unavailable: str
    proposed: str


_WORDS = by_language(
    fr=_Words("Aucune proposition nécessaire : cette réponse a été remise sur la carte et déjà vérifiée. Énonce le verdict de la soumission.",
              "La réponse doit reprendre une partie du message de l'élève.",
              "Cet exercice ne peut pas être proposé ici.", "Proposition enregistrée pour confirmation."),
    en=_Words("No proposal is needed: this answer was submitted on the card and already checked. State the verdict from the submission entry.", "The answer must be part of the learner's message.",
              "This exercise cannot be proposed here.", "Proposal recorded for confirmation."),
    nl=_Words("Geen voorstel nodig: dit antwoord is op de kaart ingediend en al gecontroleerd. Noem het oordeel uit de inzending.",
              "Het antwoord moet een deel van het bericht van de leerling zijn.",
              "Deze oefening kan hier niet worden voorgesteld.", "Voorstel opgeslagen ter bevestiging."),
    de=_Words("Kein Vorschlag nötig: Diese Antwort wurde an der Karte abgegeben und ist bereits geprüft. Nenne das Urteil aus dem Abgabeeintrag.", "Die Antwort muss ein Teil der Nachricht sein.",
              "Diese Aufgabe kann hier nicht vorgeschlagen werden.", "Vorschlag zur Bestätigung gespeichert."),
)
MARKER = Marker("marker.answer_proposed")


@dataclass(frozen=True)
class AnswerProposed:
    exercise_id: str
    answer: str = field(repr=False)
    message_id: str
    output: str
    marker: Marker = MARKER


def _normal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _word(char: str) -> bool:
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def _contains_at_word_boundaries(text: str, candidate: str) -> bool:
    start = text.find(candidate)
    while start >= 0:
        end = start + len(candidate)
        left_inside = start > 0 and _word(text[start - 1]) and _word(candidate[0])
        right_inside = end < len(text) and _word(text[end]) and _word(candidate[-1])
        if not left_inside and not right_inside:
            return True
        start = text.find(candidate, start + 1)
    return False


def propose_answer(args: ProposeAnswerArgs, ctx: TurnContext) -> AnswerProposed:
    words = _WORDS[ctx.language]
    if ctx.learner_message is None:
        raise ToolValidationError(words.no_message)
    message_id, text = ctx.learner_message
    candidate = _normal(args.answer)
    if not candidate or not _contains_at_word_boundaries(_normal(text), candidate):
        raise ToolValidationError(words.not_found)
    if (any(p.id == args.exercise_id for p in ctx.presentations) or ctx.eligible_exercise is None
            or not ctx.eligible_exercise(args.exercise_id)):
        raise ToolValidationError(words.unavailable)
    return AnswerProposed(args.exercise_id, args.answer, message_id, words.proposed)


def replay_answer(entry: ToolEntry, ctx: TurnContext) -> str:
    return _WORDS[ctx.language].proposed


def shown_answer(entry: ToolEntry, view: StoredView) -> Shown:
    return Shown(MARKER, {**entry.arguments, "message_id": entry.message_id})
