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


_WORDS = by_language(
    fr=("Ce tour ne contient pas de message de l'élève.", "La réponse doit reprendre une partie du message de l'élève.", "Cet exercice ne peut pas être proposé ici."),
    en=("This turn has no learner message.", "The answer must be part of the learner's message.", "This exercise cannot be proposed here."),
    nl=("Deze beurt bevat geen bericht van de leerling.", "Het antwoord moet een deel van het bericht van de leerling zijn.", "Deze oefening kan hier niet worden voorgesteld."),
    de=("Dieser Zug enthält keine Nachricht der lernenden Person.", "Die Antwort muss ein Teil der Nachricht sein.", "Diese Aufgabe kann hier nicht vorgeschlagen werden."),
)
MARKER = Marker("marker.answer_proposed")


@dataclass(frozen=True)
class AnswerProposed:
    exercise_id: str
    answer: str = field(repr=False)
    message_id: str
    marker: Marker = MARKER
    output: str = "Proposition enregistrée pour confirmation."


def _normal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def propose_answer(args: ProposeAnswerArgs, ctx: TurnContext) -> AnswerProposed:
    words = _WORDS[ctx.language]
    if ctx.learner_message is None:
        raise ToolValidationError(words[0])
    message_id, text = ctx.learner_message
    candidate = _normal(args.answer)
    if not candidate or candidate not in _normal(text):
        raise ToolValidationError(words[1])
    if (any(p.id == args.exercise_id for p in ctx.presentations) or ctx.eligible_exercise is None
            or not ctx.eligible_exercise(args.exercise_id)):
        raise ToolValidationError(words[2])
    return AnswerProposed(args.exercise_id, args.answer, message_id)


def replay_answer(entry: ToolEntry, ctx: TurnContext) -> str:
    return "Proposition enregistrée pour confirmation."


def shown_answer(entry: ToolEntry, view: StoredView) -> Shown:
    return Shown(MARKER, {**entry.arguments, "message_id": entry.message_id})
