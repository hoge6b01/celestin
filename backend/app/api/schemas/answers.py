"""Direct answer submissions; presentation bindings and keys never cross the wire."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.schemas.chat import Id
from app.domain.answers.kinds import Basis, Verdict


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exercise_id: Id
    answer: Annotated[str, Field(min_length=1, max_length=200)]
    source: Literal["card", "choice", "chat"]
    request_id: Annotated[str, Field(max_length=64)]
    message_id: Annotated[str, Field(min_length=1, max_length=64)] | None = None

    @model_validator(mode="after")
    def message_id_for_chat_only(self):
        if self.source == "chat" and self.message_id is None:
            raise ValueError("message_id is required for chat")
        if self.source != "chat" and "message_id" in self.model_fields_set:
            raise ValueError("message_id is only accepted for chat")
        return self


class AnswerResponse(BaseModel):
    submission_id: Id
    exercise_id: Id
    verdict: Verdict
    basis: Basis
    expected: str | None = None
    reason: str | None = None
