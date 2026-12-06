from __future__ import annotations

import logging
from datetime import UTC, datetime

import pytest

from app.domain.chapter import ChapterRecord, CourseRecord, OwnedChapter
from app.domain.errors import ChapterNotReady, ChapterUnavailable
from app.services import chapters as module
from app.services.chapters import CurriculumCache, to_lesson_chapter
from tests.fixtures.curricula import curriculum

NOW = datetime(2026, 9, 16, tzinfo=UTC)
COURSE = CourseRecord(id="c" * 32, user_id="u", name="Physique", subject="sciences", created_at=NOW, updated_at=NOW)


def owned(version: int = 1, data: object = None, pack: str | None = "# P") -> OwnedChapter:
    data = curriculum().model_dump(mode="json") if data is None else data
    chapter = ChapterRecord(
        id="h" * 32, course_id=COURSE.id, position=1, title="Titre", section_count=2, content_version=version,
        authoring_state="idle", authoring_error=None, created_at=NOW, updated_at=NOW, content_updated_at=NOW,
        source_text="s", pack=pack if version else None, curriculum=data if version else None,
    )
    return OwnedChapter(course=COURSE, chapter=chapter)


def test_lesson_chapter_carries_subject_and_version():
    lesson = to_lesson_chapter(owned(version=3), CurriculumCache())
    assert lesson.subject == "sciences"
    assert lesson.title == "Titre" and lesson.pack == "# P"


def test_parsed_once_per_version(monkeypatch):
    calls = []
    real = module.curriculum_from_json
    monkeypatch.setattr(module, "curriculum_from_json", lambda data, language="fr": calls.append(1) or real(data, language))
    cache = CurriculumCache()
    to_lesson_chapter(owned(version=1), cache)
    to_lesson_chapter(owned(version=1), cache)
    assert len(calls) == 1
    to_lesson_chapter(owned(version=2), cache)
    assert len(calls) == 2


def test_cache_is_bounded():
    cache = CurriculumCache(size=2)
    data = curriculum().model_dump(mode="json")
    for version in range(1, 4):
        cache.get("h", version, data)
    assert len(cache._items) == 2 and ("h", 1) not in cache._items


def test_keys_are_cached_by_content_version():
    pack = "## 6. Exercices\n### 6.1\n#### 6.1.1\nCalcule 6-2.\n**Clé:** number 4\n"
    cache = CurriculumCache()
    first = to_lesson_chapter(owned(version=1, pack=pack), cache)
    assert first.keys["6.1.1"].key.quantity.value == 4
    updated = pack.replace("6-2", "6-1").replace("number 4", "number 5")
    assert to_lesson_chapter(owned(version=1, pack=updated), cache).keys == first.keys
    assert to_lesson_chapter(owned(version=2, pack=updated), cache).keys["6.1.1"].key.quantity.value == 5


def test_content_and_lesson_share_cached_keys_and_template_section(monkeypatch):
    from app.api.routes.courses import _content

    pack = ("## 1. Introduction\n**Clé:** legend\n## 6. Exercices\n### 6.1\n"
            "#### 6.1.1\nCalcule 6-2.\n**Clé:** number 4\n")
    calls = []
    real = module.parse_pack
    monkeypatch.setattr(module, "parse_pack", lambda text, language, section: (
        calls.append(section) or real(text, language, section)))
    cache = CurriculumCache()
    chapter = owned(version=1, pack=pack)
    first = _content(chapter, False, "fr", cache)
    second = _content(chapter, False, "fr", cache)
    lesson = to_lesson_chapter(chapter, cache)
    assert [(key.ref, key.status) for key in first.keys] == [("6.1.1", "material")]
    assert second.keys == first.keys and set(lesson.keys) == {"6.1.1"}
    assert calls == [6]
    cache.get_keys(chapter.chapter.id, 1, pack, "fr", 1)
    assert calls == [6, 1]


def test_not_ready_chapter():
    with pytest.raises(ChapterNotReady):
        to_lesson_chapter(owned(version=0), CurriculumCache())


def test_invalid_stored_curriculum_is_unavailable_and_logged(caplog):
    with caplog.at_level(logging.ERROR), pytest.raises(ChapterUnavailable):
        to_lesson_chapter(owned(data={"id": "x", "title": "T", "sections": []}), CurriculumCache())
    assert any(r.message == "chapter_invalid" for r in caplog.records)


def test_labels_share_versioned_key_cache():
    pack = "## 6. Exercices\n### 6.1\n#### 6.1.1\n**Rappel:** À revoir\nCalculer.\n**Clé:** number 4\n"
    cache = CurriculumCache()
    first = to_lesson_chapter(owned(version=1, pack=pack), cache)
    assert first.labels == {"6.1.1": "À revoir"}
    changed = pack.replace("À revoir", "Autre marque")
    assert to_lesson_chapter(owned(version=1, pack=changed), cache).labels == first.labels
    assert to_lesson_chapter(owned(version=2, pack=changed), cache).labels == {"6.1.1": "Autre marque"}


def test_exercise_heading_cache_is_versioned_and_does_not_parse_keys(monkeypatch):
    pack = "## 6. Exercises\n### 6.1 Topic\n#### 6.1.1 First\n**Clé:** number 4\n"
    cache = CurriculumCache()
    calls = []
    real = module.exercise_headings
    monkeypatch.setattr(module, "exercise_headings", lambda text, section: calls.append(section) or real(text, section))
    monkeypatch.setattr(module, "parse_pack", lambda *args: pytest.fail("must not parse keys"))
    assert cache.get_exercise_refs("chapter", 1, pack, 6) == {"6.1.1"}
    assert cache.get_exercise_refs("chapter", 1, pack.replace("6.1.1", "6.1.2"), 6) == {"6.1.1"}
    assert cache.get_exercise_refs("chapter", 2, pack.replace("6.1.1", "6.1.2"), 6) == {"6.1.2"}
    assert calls == [6, 6]
