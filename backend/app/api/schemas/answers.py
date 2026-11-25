"""Direct answer submissions; presentation bindings and keys never cross the wire."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

from app.api.schemas.chat import Id
from app.domain.answers.kinds import Basis, Verdict


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exercise_id: Id
    answer: Annotated[str, Field(min_length=1, max_length=200)]
    source: Literal["card", "choice"]
    request_id: Annotated[str, Field(max_length=64)]


class AnswerResponse(BaseModel):
    submission_id: Id
    exercise_id: Id
    verdict: Verdict
    basis: Basis
    expected: str | None = None
    reason: str | None = None
