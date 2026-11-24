"""A presentation awaiting the same transaction as its board card."""
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PendingPresentation:
    id: str
    course_id: str
    chapter_id: str
    section_id: str
    content_version: int
    binding: dict[str, Any]
    status: str
