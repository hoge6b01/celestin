"""Révision controller: HTTP and SSE framing only (spec 020).

Three routes. The page reads the course's chapters, the live révision and the latest
self-assessments in one call; « Commencer la révision » / « Nouvelle révision » posts the
chosen chapters and gets the same body back; a turn names its révision, and is appended
once, after it ended, with its results, as a discussion's is. Every route resolves the course through `owned_course`: 404 for another
student's course, never 403.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    AiReady,
    ReposDep,
    RevisionServiceDep,
    StudentDep,
    TutorServiceDep,
    owned_course,
    revision_context,
)
from app.api.schemas.events import TurnEnd, TurnEvent
from app.api.schemas.revision import (
    CheckedExerciseDTO,
    ReviewLabelRequest,
    RevisionChapterDTO,
    RevisionDTO,
    RevisionResultDTO,
    RevisionSectionDTO,
    RevisionTurnRequest,
    RevisionView,
    StartRevisionRequest,
)
from app.api.sse import StoredTurn, turn_response
from app.api.turn_wait import after_turn_released
from app.api.stored import stored_entry
from app.db.repositories import ConversationRecord
from app.domain.chapter import CourseRecord
from app.domain.locale import Locale
from app.domain.errors import TutorError
from app.domain.user import User
from app.services import conversations
from app.services.conversations import entries_from_events
from app.services.revision import MODE, CourseChapter, RevisionService, scope_versions
from app.services.tools.context import StoredView

log = logging.getLogger(__name__)
router = APIRouter()


def _dto(conversation: ConversationRecord, chapters: list[CourseChapter], locale: Locale,
         revisions: RevisionService) -> RevisionDTO:
    view = StoredView(chapters={c.record.id: c.lesson.curriculum for c in chapters if c.lesson is not None})
    entries = conversations.stored_entries(conversation)
    ids = [card["exercise_id"] for entry in entries if (card := conversations.card_of(entry))
           and isinstance(card.get("exercise_id"), str)]
    eligibility = revisions.presentation_eligibility(conversation.user_id, ids)
    return RevisionDTO(
        id=conversation.id,
        chapter_ids=list(scope_versions(conversation)),
        entries=[stored_entry(entry, locale, MODE, view, eligibility) for entry in entries],
        entry_count=conversation.entry_count,
        created_at=conversation.created_at,
    )


def _chapter(chapter: CourseChapter) -> RevisionChapterDTO:
    record, lesson, progress = chapter.record, chapter.lesson, chapter.progress
    sections = [
        RevisionSectionDTO(
            id=s.id, index=s.index, kind=s.kind, title=s.title, state=progress.state_of(s.id)
        )
        for s in (lesson.curriculum.sections if lesson is not None else ())
    ]
    return RevisionChapterDTO(
        id=record.id,
        position=record.position,
        title=record.title,
        ready=lesson is not None,
        section_count=len(sections),
        done_count=sum(1 for s in sections if s.state == "done"),
        skipped_count=sum(1 for s in sections if s.state == "skipped"),
        sections=sections,
    )


def _view(
    user: User,
    course: CourseRecord,
    revisions: RevisionService,
    chapters: list[CourseChapter],
    live: ConversationRecord | None,
) -> RevisionView:
    """The page's one read, from the chapters already loaded: the GET's answer, and the POST's."""
    results = revisions.results(user.id, course, chapters)
    return RevisionView(
        revision=_dto(live, chapters, user.locale, revisions) if live is not None else None,
        chapters=[_chapter(c) for c in chapters],
        checked=[CheckedExerciseDTO(chapter_id=item.chapter_id, section_id=item.section_id,
            exercise_ref=item.exercise_ref, task_text=item.task_text, verdict=item.verdict, basis=item.basis,
            review=item.review, review_source=item.review_source, at=item.at)
            for group in revisions.checked_results(user.id, course, chapters).values() for item in group],
        results=[
            RevisionResultDTO(chapter_id=chapter_id, section_id=section_id, outcome=noted.outcome, at=noted.at)
            for (chapter_id, section_id), noted in results.items()
        ],
    )


@router.get("/courses/{course_id}/revision")
async def read_revision(
    course_id: str, user: StudentDep, repos: ReposDep, revisions: RevisionServiceDep, response: Response
) -> RevisionView:
    """The live révision or null, every chapter of the course with its sections' states, and the latest
    self-assessment per section. A pure read apart from the lazy `content_changed` close."""

    def work() -> RevisionView:
        course = owned_course(user, course_id, repos)
        chapters = revisions.chapters(user.id, course)
        return _view(user, course, revisions, chapters, revisions.live(user.id, course, chapters))

    response.headers["Cache-Control"] = "no-store"
    return await run_in_threadpool(work)


@router.post("/courses/{course_id}/revision", status_code=201)
async def start_revision(
    course_id: str,
    payload: StartRevisionRequest,
    user: StudentDep,
    repos: ReposDep,
    revisions: RevisionServiceDep,
) -> RevisionView:
    """« Commencer la révision » and « Nouvelle révision »: the live one is closed as `replaced` and a new empty
    one starts on the chosen chapters. Progress and the paths are untouched. The answer is the page's read (the
    GET's body), built from the chapters the start already read, so the page needs no second read."""

    def work() -> RevisionView:
        course = owned_course(user, course_id, repos)
        conversation, chapters = revisions.start(user.id, course, list(payload.chapter_ids))
        return _view(user, course, revisions, chapters, conversation)

    return await run_in_threadpool(work)


@router.put("/courses/{course_id}/revision/labels", status_code=204)
async def set_review_label(course_id: str, payload: ReviewLabelRequest, user: StudentDep,
                           repos: ReposDep, revisions: RevisionServiceDep) -> Response:
    def work():
        course = owned_course(user, course_id, repos)
        try:
            revisions.set_review_label(user.id, course, payload.chapter_id, payload.exercise, payload.review)
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid exercise") from None
    await run_in_threadpool(work)
    return Response(status_code=204)


@router.post("/revision/turn", dependencies=[AiReady])
async def revision_turn(
    payload: RevisionTurnRequest,
    request: Request,
    tutor: TutorServiceDep,
    user: StudentDep,
    repos: ReposDep,
    revisions: RevisionServiceDep,
) -> StreamingResponse:
    # Everything that can fail on our side fails before the stream opens, so it can still be an HTTP status.
    def prepare():
        course = owned_course(user, payload.course_id, repos)
        opened = revisions.open_revision(user.id, course, payload.revision_id, after_submission=payload.message is None)
        read, added = revisions.turn_entries(opened.conversation, payload.message)
        ctx = revision_context(user, course, opened)
        if added:
            learner = added[0]
            ctx.learner_message = (learner.id, learner.text)

        def eligible(exercise_id: str) -> bool:
            try:
                item, live = repos.conversations.presentation_for_submission(user.id, exercise_id)
            except TutorError:
                return False
            return (item.mode == "revision" and item.course_id == payload.course_id
                    and live.id == opened.conversation.id and item.conversation_id == opened.conversation.id)

        ctx.eligible_exercise = eligible
        items = tutor.build_revision_input(course.subject, read, ctx)
        lease = repos.conversations.acquire_turn(user.id, opened.conversation.id, opened.conversation.entry_count)
        return opened.conversation, ctx, added, items, lease

    conversation, ctx, added, items, lease = await after_turn_released(prepare)

    async def store(produced: list[TurnEvent], _: TurnEnd) -> StoredTurn:
        """One write, after the turn ended, with the turn's results: a provider failure or a disconnect never
        reaches here, so nothing half-finished is stored, and no result without its call (D6)."""
        entries = [*added, *entries_from_events(produced)]
        await run_in_threadpool(revisions.append, conversation, entries, tuple(ctx.presentations), lease)
        ids = [presentation.id for presentation in ctx.presentations]
        eligibility = await run_in_threadpool(repos.conversations.presentation_eligibility, user.id, ids)
        return StoredTurn([ident for ident in ids if eligibility.get(ident, (False, None))[0]],
                          added[0].id if added else None)

    async def release() -> None:
        await run_in_threadpool(repos.conversations.release_turn, conversation.id, lease)

    async def renew() -> bool:
        return await run_in_threadpool(repos.conversations.renew_turn, conversation.id, lease)

    return turn_response(tutor, items, ctx, request, on_complete=store, on_close=release, renew_lease=renew)
