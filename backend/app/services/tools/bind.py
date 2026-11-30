"""Bind a board card to a material key or a certified task, never exposing the key."""
from __future__ import annotations

import logging
import re
from uuid import uuid4

from app.domain.answers.keys import exercise_statement
from app.domain.answers.kinds import ChoiceKey, Rule
from app.domain.answers.presentations import PendingPresentation
from app.domain.answers.variants import Evaluate, NotCheckable, Solve, task_key, task_statement
from app.domain.board import BoundCheckQuestionCard, BoundExerciseCard, CheckQuestionCard, ExerciseCard
from app.domain.language import by_language
from app.services.tools.context import TurnContext

log = logging.getLogger(__name__)

_UNBOUND = by_language(
    fr="Cette question ne peut pas être vérifiée automatiquement : {reason}. Accompagne sans porter de jugement.",
    en="This question cannot be checked automatically: {reason}. Guide without judging.",
    nl="Deze vraag kan niet automatisch worden nagekeken: {reason}. Begeleid zonder oordeel.",
    de="Diese Aufgabe ist nicht automatisch prüfbar: {reason}. Begleite ohne Urteil.",
)
_REASONS = by_language(
    fr={"scope": "aucun contexte de section unique", "spec": "demande de vérification ambiguë",
        "key": "aucune clé utilisable", "statement": "énoncé non isolable", "choice": "choix incompatibles",
        "task": "tâche non calculable",
        "chapter": "chapitre inconnu", "section": "section absente du chapitre ou ne couvrant pas la référence", "ambiguous_chapter": "référence dans plusieurs chapitres (chapitres {numbers}) ; indique chapter"},
    en={"scope": "no unique section context", "spec": "ambiguous checking request",
        "key": "no usable key", "statement": "statement cannot be isolated", "choice": "incompatible choices",
        "task": "task cannot be computed",
        "chapter": "unknown chapter", "section": "section absent from chapter or not covering the reference", "ambiguous_chapter": "reference in multiple chapters (chapters {numbers}); provide chapter"},
    nl={"scope": "geen eenduidige sectie", "spec": "dubbelzinnig controleverzoek",
        "key": "geen bruikbare sleutel", "statement": "opgave kan niet worden afgebakend", "choice": "keuzes komen niet overeen",
        "task": "opgave kan niet worden berekend",
        "chapter": "onbekend hoofdstuk", "section": "sectie ontbreekt in het hoofdstuk of dekt de verwijzing niet", "ambiguous_chapter": "verwijzing in meerdere hoofdstukken (hoofdstukken {numbers}); geef chapter op"},
    de={"scope": "kein eindeutiger Abschnitt", "spec": "mehrdeutige Prüfanfrage",
        "key": "kein verwendbarer Schlüssel", "statement": "Aufgabe lässt sich nicht sicher abgrenzen", "choice": "Antwortmöglichkeiten passen nicht",
        "task": "Aufgabe ist nicht berechenbar",
        "chapter": "unbekanntes Kapitel", "section": "Abschnitt fehlt im Kapitel oder umfasst die Referenz nicht", "ambiguous_chapter": "Referenz in mehreren Kapiteln (Kapitel {numbers}); gib chapter an"},
)
_AVAILABLE = by_language(
    fr="Références de clés disponibles : {refs}.",
    en="Available key references: {refs}.",
    nl="Beschikbare sleutelverwijzingen: {refs}.",
    de="Verfügbare Schlüsselreferenzen: {refs}.",
)
_NONE = by_language(fr="aucune", en="none", nl="geen", de="keine")
_CHAPTER = by_language(fr="Chapitre {number}", en="Chapter {number}", nl="Hoofdstuk {number}", de="Kapitel {number}")


def normalise_exercise_ref(reference: str) -> str:
    """Canonicalise only the understood exercise-reference syntax, never infer a part."""
    match = re.fullmatch(r"\s*§?\s*(\d+\.\d+\.\d+)\s*([a-z]\)(?:\s+[a-z])?)?\s*", reference, re.I)
    if not match:
        return reference.strip()
    return match.group(1) + (" " + " ".join(match.group(2).split()) if match.group(2) else "")


_REVIEW = by_language(
    fr="La solution du matériel doit être vérifiée. Accompagne sans porter de jugement.",
    en="The material's solution needs review. Guide without judging.",
    nl="De oplossing in het materiaal moet worden nagekeken. Begeleid zonder oordeel.",
    de="Die Lösung im Material muss geprüft werden. Begleite ohne Urteil.",
)


def _covers(reference: str, entry: str) -> bool:
    exercise = reference.split()[0]
    if match := re.match(r"^\s*(\d+\.\d+\.\d+)", entry):
        return exercise == match.group(1)
    if match := re.match(r"^\s*§\s?(\d+(?:\.\d+)?)", entry):
        return exercise.startswith(match.group(1) + ".")
    return False


def bind(card: ExerciseCard | CheckQuestionCard, ctx: TurnContext):
    check = card.check
    if check is None:
        return card, None
    plain = card.model_copy(update={"check": None})
    if not ctx.bind_checks:
        return plain, None
    def unbound(reason: str, refs=(), numbers=""):
        fields = {"user_id": ctx.user_id, "chapter_id": ctx.chapter_id, "mode": ctx.mode, "reason": reason}
        if reason == "key":
            fields["exercise_ref"] = check.exercise
        log.info("exercise_unbound", extra=fields)
        output = _UNBOUND[ctx.language].format(reason=_REASONS[ctx.language][reason].format(numbers=numbers))
        if reason == "key":
            references = sorted(refs)
            output += " " + _AVAILABLE[ctx.language].format(refs=", ".join(references) or _NONE[ctx.language])
        return plain, output

    if not ctx.course_id or ctx.mode not in ("parcours", "revision"):
        return unbound("scope")
    if (check.exercise is None) == (check.task is None):
        return unbound("spec")
    exercise_ref = normalise_exercise_ref(check.exercise) if check.exercise is not None else None
    if ctx.mode == "revision":
        chapters = ctx.scope.chapters
        if check.chapter is not None:
            chapters = tuple(chapter for chapter in chapters if chapter.number == check.chapter)
            if not chapters:
                return unbound("chapter")
        if exercise_ref is not None:
            available = [f"{_CHAPTER[ctx.language].format(number=chapter.number)}: " +
                         (", ".join(sorted(ref for ref, key in chapter.keys.items() if key.status != "needs_review")) or _NONE[ctx.language])
                         for chapter in ctx.scope.chapters]
            matching = tuple(chapter for chapter in chapters if exercise_ref in chapter.keys)
            if not matching:
                return unbound("key", available)
            if check.chapter is None and len(matching) != 1:
                return unbound("ambiguous_chapter", numbers=", ".join(str(chapter.number) for chapter in matching))
            choices = [(chapter, section) for chapter in matching for section in chapter.curriculum.sections
                       if exercise_ref in chapter.keys and any(_covers(exercise_ref, ref) for ref in section.exercises)]
        else:
            choices = [(chapter, section) for chapter in chapters for section in chapter.curriculum.sections]
            if sum(len(chapter.curriculum.sections) for chapter in ctx.scope.chapters) != 1 and (check.chapter is None or check.section is None):
                return unbound("scope")
        if check.section is not None:
            choices = [(chapter, section) for chapter, section in choices if section.id == check.section]
            if not choices:
                return unbound("section")
        if len(choices) != 1:
            return unbound("scope")
        chapter, section = choices[0]
        chapter_id, section_id, version, pack, keys = chapter.id, section.id, chapter.version, chapter.pack, chapter.keys
    else:
        chapter_id, section_id, version, pack, keys = ctx.chapter_id, ctx.presentation_section, ctx.content_version, ctx.pack, ctx.keys
        if not chapter_id or not section_id or not pack:
            return unbound("scope")
    bound_cls = BoundCheckQuestionCard if isinstance(card, CheckQuestionCard) else BoundExerciseCard
    if check.exercise is not None:
        key = keys.get(exercise_ref)
        if key is None:
            return unbound("key", (ref for ref, value in keys.items() if value.status != "needs_review"))
        statement = exercise_statement(pack, exercise_ref, ctx.language, pack_key=key)
        if statement is None:
            return unbound("statement")
        data = plain.model_dump(mode="json")
        if isinstance(card, CheckQuestionCard):
            if not isinstance(key.key, ChoiceKey):
                return unbound("choice")
            data.update(question=statement, options=[{"id": option, "text": option} for option in key.key.options])
        else:
            data.update(statement=statement, drawing=None)
        if key.status == "needs_review":
            log.info("exercise_unbound", extra={"user_id": ctx.user_id, "chapter_id": chapter_id,
                                                "mode": ctx.mode, "reason": "needs_review"})
            return bound_cls.model_validate({**data, "status": "needs_review"}), _REVIEW[ctx.language]
        status, binding = key.status, {"exercise": exercise_ref}
    else:
        if isinstance(card, CheckQuestionCard):
            return unbound("choice")
        args = check.task
        assert args is not None
        if args.solve is not None and args.evaluate is None and args.at is None:
            task = Solve(args.solve, args.variable)
        elif args.solve is None and args.evaluate is not None and args.at is not None:
            task = Evaluate(args.evaluate, args.variable, args.at)
        else:
            return unbound("task")
        rule = Rule("round", round=args.round) if args.round is not None else Rule()
        if isinstance(task_key(task, args.kind, rule, ctx.language), NotCheckable):
            return unbound("task")
        data = plain.model_dump(mode="json")
        data.update(statement=task_statement(task, rule, ctx.language), drawing=None)
        status, binding = "computed", {"task": args.model_dump(mode="json"), "kind": args.kind,
                                      "rule": {"mode": rule.mode, "round": rule.round}}
    exercise_id = uuid4().hex
    ctx.presentations.append(PendingPresentation(exercise_id, ctx.course_id, chapter_id, section_id, version, binding, status))
    log.info("exercise_bound", extra={"user_id": ctx.user_id, "chapter_id": chapter_id,
                                      "exercise_id": exercise_id, "mode": ctx.mode, "status": status})
    return bound_cls.model_validate({**data, "exercise_id": exercise_id, "exercise_ref": exercise_ref, "status": status}), None
