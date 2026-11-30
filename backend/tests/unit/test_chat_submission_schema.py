import pytest
from pydantic import ValidationError
from app.api.schemas.answers import AnswerRequest


BASE = {"exercise_id": "a" * 32, "answer": "3", "request_id": "request"}


@pytest.mark.parametrize("source, message_id", [("chat", "m"), ("card", None), ("choice", None)])
def test_valid_submission(source, message_id):
    data = {**BASE, "source": source}
    if message_id is not None:
        data["message_id"] = message_id
    assert AnswerRequest.model_validate(data).message_id == message_id


@pytest.mark.parametrize("extra", [
    {"source": "chat"}, {"source": "chat", "message_id": None},
    {"source": "chat", "message_id": ""}, {"source": "chat", "message_id": "x" * 65},
    {"source": "card", "message_id": "m"}, {"source": "choice", "message_id": None},
    {"source": "voice", "message_id": "m"},
])
def test_invalid_submission(extra):
    with pytest.raises(ValidationError):
        AnswerRequest.model_validate({**BASE, **extra})


def test_service_idempotency_compares_message_id():
    from app.db.repositories import SubmissionRecord
    from app.domain.errors import RequestConflict
    from app.services.answers import _same_request

    row = SubmissionRecord("s", "u", "exercise", "request", "chat", "3", "correct", "material", None, None, "m")
    assert _same_request(row, "exercise", "3", "chat", "m") is row
    with pytest.raises(RequestConflict):
        _same_request(row, "exercise", "3", "chat", "other")
