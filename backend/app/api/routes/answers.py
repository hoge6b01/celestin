"""A direct, authenticated checker submission; no model call is involved."""
from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurriculumCacheDep, ReposDep, SettingsDep, StudentDep
from app.api.schemas.answers import AnswerRequest, AnswerResponse
from app.services.answers import AnswerService

router = APIRouter()


@router.post("/answers", response_model=AnswerResponse, response_model_exclude_none=True)
async def submit_answer(payload: AnswerRequest, user: StudentDep, repos: ReposDep,
                        curricula: CurriculumCacheDep, settings: SettingsDep) -> AnswerResponse:
    service = AnswerService(repos, curricula, settings)
    result = await run_in_threadpool(service.submit, user.id, payload.exercise_id, payload.request_id,
                                     payload.answer, payload.source, payload.message_id)
    return AnswerResponse(submission_id=result.id, exercise_id=result.presentation_id, verdict=result.verdict,
                          basis=result.basis, expected=result.expected, reason=result.reason)
