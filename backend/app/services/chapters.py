"""Stored chapters as lessons (005 design 3.3, 3.11).

A turn needs the parsed curriculum; parsing the stored JSON once per content
version keeps a turn to one extra query and no repeated validation.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from types import MappingProxyType
from collections.abc import Mapping

from pydantic import ValidationError

from app.domain.chapter import LessonChapter, OwnedChapter
from app.domain.answers.keys import PackKey, parse_pack
from app.domain.curriculum import Curriculum, curriculum_from_json
from app.domain.errors import ChapterNotReady, ChapterUnavailable
from app.domain.language import DEFAULT_COURSE_LANGUAGE, CourseLanguage
from app.domain.pack import exercise_headings
from app.domain.subject import Subject
from app.services.prompts import PromptLibrary

log = logging.getLogger(__name__)


class CurriculumCache:
    def __init__(self, size: int = 256, prompts: PromptLibrary | None = None) -> None:
        self._size = size
        self._prompts = prompts or PromptLibrary(Path(__file__).resolve().parents[2] / "prompts")
        self._items: OrderedDict[tuple[str, int], Curriculum] = OrderedDict()
        self._keys: OrderedDict[tuple[str, int, int], tuple[Mapping[str, PackKey], Mapping[str, str]]] = OrderedDict()
        self._exercise_refs: OrderedDict[tuple[str, int, int], frozenset[str]] = OrderedDict()
        self._lock = Lock()  # routes read it from the threadpool

    def get(
        self, chapter_id: str, version: int, data: object, language: CourseLanguage = DEFAULT_COURSE_LANGUAGE
    ) -> Curriculum:
        key = (chapter_id, version)
        with self._lock:
            found = self._items.get(key)
            if found is not None:
                self._items.move_to_end(key)
                return found
        parsed = curriculum_from_json(data, language)
        with self._lock:
            self._items[key] = parsed
            while len(self._items) > self._size:
                self._items.popitem(last=False)
        return parsed

    def template(self, subject: Subject, language: CourseLanguage):
        return self._prompts.template(subject, language)

    def exercises_section(self, subject: Subject, language: CourseLanguage) -> int:
        return self.template(subject, language).exercises_section

    def get_exercise_refs(self, chapter_id: str, version: int, pack: str, exercises_section: int) -> frozenset[str]:
        cache_key = (chapter_id, version, exercises_section)
        with self._lock:
            cached = self._exercise_refs.get(cache_key)
            if cached is not None:
                self._exercise_refs.move_to_end(cache_key)
                return cached
        refs = exercise_headings(pack, exercises_section)
        with self._lock:
            self._exercise_refs[cache_key] = refs
            while len(self._exercise_refs) > self._size:
                self._exercise_refs.popitem(last=False)
        return refs

    def get_pack_data(self, chapter_id: str, version: int, pack: str, language: CourseLanguage,
                 exercises_section: int) -> tuple[Mapping[str, PackKey], Mapping[str, str]]:
        cache_key = (chapter_id, version, exercises_section)
        with self._lock:
            found = self._keys.get(cache_key)
            if found is not None:
                self._keys.move_to_end(cache_key)
                return found
        parsed, labels, _ = parse_pack(pack, language, exercises_section)
        frozen = (MappingProxyType(parsed), MappingProxyType(labels))
        with self._lock:
            self._keys[cache_key] = frozen
            while len(self._keys) > self._size:
                self._keys.popitem(last=False)
        return frozen


    def get_keys(self, chapter_id: str, version: int, pack: str, language: CourseLanguage,
                 exercises_section: int) -> Mapping[str, PackKey]:
        return self.get_pack_data(chapter_id, version, pack, language, exercises_section)[0]


def to_lesson_chapter(owned: OwnedChapter, cache: CurriculumCache) -> LessonChapter:
    """`ChapterNotReady` before the first adoption; `ChapterUnavailable` when the
    stored content no longer validates (rules tightened since it was saved)."""
    chapter = owned.chapter
    if not chapter.ready or chapter.pack is None or chapter.curriculum is None:
        raise ChapterNotReady()
    try:
        curriculum = cache.get(chapter.id, chapter.content_version, chapter.curriculum, owned.course.language)
    except ValidationError as exc:
        log.error("chapter_invalid", extra={"chapter_id": chapter.id, "issues": exc.error_count()})
        raise ChapterUnavailable() from exc
    keys, labels = cache.get_pack_data(chapter.id, chapter.content_version, chapter.pack, owned.course.language,
                                       cache.exercises_section(owned.course.subject, owned.course.language))
    return LessonChapter(
        id=chapter.id,
        subject=owned.course.subject,
        language=owned.course.language,
        title=chapter.title or curriculum.title,
        pack=chapter.pack,
        curriculum=curriculum,
        version=chapter.content_version,
        keys=keys, labels=labels,
    )
