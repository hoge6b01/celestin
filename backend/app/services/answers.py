"""Resolve a presentation, check an answer and atomically record the result."""
from __future__ import annotations

import logging
import re
from time import monotonic
from typing import get_args
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db.repositories import Repositories, SubmissionRecord
from app.domain.answers.check import check, key_kind
from app.domain.answers.kinds import Checked, Kind, Rule
from app.domain.answers.variants import Evaluate, NotCheckable, Solve, task_key
from app.domain.errors import ExerciseUnavailable, RequestConflict, TutorError
from app.services.chapters import CurriculumCache, to_lesson_chapter

log = logging.getLogger(__name__)


def _same_request(row: SubmissionRecord, exercise_id: str, answer: str, source: str, message_id: str | None) -> SubmissionRecord:
    if (row.presentation_id, row.answer, row.source, row.message_id) != (exercise_id, answer, source, message_id):
        raise RequestConflict()
    return row


class AnswerService:
    def __init__(self, repos: Repositories, cache: CurriculumCache, settings: Settings) -> None:
        self._repos, self._cache, self._settings = repos, cache, settings

    def submit(self, user_id: str, exercise_id: str, request_id: str, answer: str, source: str,
               message_id: str | None = None) -> SubmissionRecord:
        started = monotonic()
        try:
            if existing := self._repos.conversations.submission_by_request(user_id, request_id):
                return _same_request(existing, exercise_id, answer, source, message_id)
            presentation, live = self._repos.conversations.presentation_for_submission(user_id, exercise_id)
            owned = self._repos.chapters.get_owned(user_id, presentation.course_id, presentation.chapter_id)
            if owned is None or owned.chapter.content_version != presentation.content_version:
                raise ExerciseUnavailable("content_changed")
            chapter = to_lesson_chapter(owned, self._cache)
            kind = "number"
            if presentation.status in ("material", "agrees"):
                ref = presentation.binding.get("exercise")
                key = chapter.keys.get(ref) if isinstance(ref, str) else None
                if key is None or key.status != presentation.status:
                    raise ExerciseUnavailable("key_unavailable")
                actual_key = key.key
                basis = "both" if presentation.status == "agrees" else "material"
                kind = key_kind(actual_key)
                unavailable = None
            elif presentation.status == "computed":
                args = presentation.binding.get("task") or {}
                kind = presentation.binding.get("kind")
                rule_data = presentation.binding.get("rule") or {}
                if (not isinstance(args, dict) or kind not in get_args(Kind) or not isinstance(rule_data, dict)
                        or not isinstance(args.get("variable"), str)
                        or not re.fullmatch(r"[a-z]", args["variable"])):
                    raise ExerciseUnavailable("binding_invalid")
                if isinstance(args.get("solve"), str):
                    task = Solve(args["solve"], args["variable"])
                elif isinstance(args.get("evaluate"), str) and isinstance(args.get("at"), str):
                    task = Evaluate(args["evaluate"], args["variable"], args["at"])
                else:
                    raise ExerciseUnavailable("binding_invalid")
                mode, digits = rule_data.get("mode"), rule_data.get("round")
                if mode not in ("exact", "round") or (mode == "round" and
                    (not isinstance(digits, int) or isinstance(digits, bool) or not -3 <= digits <= 6)):
                    raise ExerciseUnavailable("binding_invalid")
                rule = Rule("round", round=digits) if mode == "round" else Rule()
                try:
                    computed = task_key(task, kind, rule, chapter.language)
                except Exception as exc:
                    log.warning("check_failed", extra={"exercise_id": exercise_id, "reason": type(exc).__name__})
                    computed = NotCheckable("checker_error")
                actual_key = None if isinstance(computed, NotCheckable) else computed
                unavailable = computed.reason if isinstance(computed, NotCheckable) else None
                basis = "computed"
            else:
                raise ExerciseUnavailable("key_unavailable")
            try:
                checked = (Checked("undecided", kind, basis, reason=unavailable) if unavailable
                           else check(actual_key, answer, chapter.language, basis))
            except Exception as exc:  # Never log the exception text, which may include the answer or material.
                log.warning("check_failed", extra={"exercise_id": exercise_id, "reason": type(exc).__name__})
                checked = Checked("undecided", kind, basis, reason="checker_error")
            result = self._repos.conversations.store_submission(
                user_id, exercise_id, request_id, answer, source, checked, live.id, live.entry_count,
                max_entries=self._settings.discussion_max_entries, max_chars=self._settings.discussion_max_chars,
                message_id=message_id,
            )
            log.info("answer_checked", extra={"user_id": user_id, "exercise_id": exercise_id,
                "submission_id": result.id, "kind": checked.kind, "verdict": result.verdict,
                "basis": result.basis, "ms": round((monotonic() - started) * 1000)})
            return result
        except SQLAlchemyError:
            log.warning("answer_refused", extra={"user_id": user_id, "exercise_id": exercise_id, "reason": "storage"})
            raise TutorError() from None
        except TutorError as exc:
            log.info("answer_refused", extra={"user_id": user_id, "exercise_id": exercise_id, "reason": exc.code})
            raise
