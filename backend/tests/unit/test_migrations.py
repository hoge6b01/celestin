"""004 design 3.8: the migrations and the models agree, and the check bites."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext

from app.db.base import Base, make_engine
from app.db.schema import alembic_config, check_schema
from app.domain.errors import SchemaOutdated


def test_head_matches_the_models(tmp_path) -> None:
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], diff
    check_schema(engine)


@pytest.mark.parametrize("start", [None, "0014"])
def test_answer_checker_migration_up_and_down(tmp_path, start) -> None:
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'answer.db'}"
    if start:
        command.upgrade(alembic_config(url), start)
        with make_engine(url).begin() as conn:
            conn.execute(text("insert into users (id, email, name, password_hash, role, locale, enabled, created_at) "
                              "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', 1, '2026-01-01 00:00:00')"))
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    inspector = inspect(engine)
    tables = {"exercise_presentations", "answer_submissions", "conversation_turn_leases"}
    assert tables <= set(inspector.get_table_names())
    assert "expected" in {column["name"] for column in inspector.get_columns("answer_submissions")}
    lease_columns = {column["name"]: column for column in inspector.get_columns("conversation_turn_leases")}
    assert lease_columns["max_expires_at"]["nullable"] is False
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
        if start:
            assert conn.execute(text("select name from users where id='u1'")).scalar_one() == "Ana"
    command.downgrade(alembic_config(url), "0014")
    assert not tables & set(inspect(engine).get_table_names())
    if start:
        with engine.connect() as conn:
            assert conn.execute(text("select name from users where id='u1'")).scalar_one() == "Ana"
    command.upgrade(alembic_config(url), "head")
    assert tables <= set(inspect(engine).get_table_names())


@pytest.mark.parametrize("deleted", ["users", "courses", "chapters"])
def test_answer_checker_constraints_and_cascades(repos, db_engine, deleted) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    user = repos.users.create("checker@example.test", "A", "hash")
    course = repos.courses.create(user.id, "Math", "mathematics", max_courses=30)
    chapter = repos.chapters.create(course.id, "source", max_chapters=40)
    params = {"u": user.id, "c": course.id, "ch": chapter.id}
    insert = text("insert into exercise_presentations (id,user_id,course_id,chapter_id,section_id,mode,content_version,binding,status,created_at) values ('p',:u,:c,:ch,'s','parcours',1,'{}','material',CURRENT_TIMESTAMP)")
    with db_engine.begin() as conn:
        conn.execute(insert, params)
        conn.execute(text("insert into answer_submissions (id,user_id,presentation_id,request_id,source,answer,verdict,basis,created_at) values ('a',:u,'p','r','card','1','correct','material',CURRENT_TIMESTAMP)"), params)
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(text("insert into answer_submissions (id,user_id,presentation_id,request_id,source,answer,verdict,basis,created_at) values ('b',:u,'p','r','card','1','correct','material',CURRENT_TIMESTAMP)"), params)
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(text("update exercise_presentations set mode='invalid' where id='p'"))
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(text("update answer_submissions set answer='' where id='a'"))
    key = {"users": user.id, "courses": course.id, "chapters": chapter.id}[deleted]
    with db_engine.begin() as conn:
        conn.execute(text(f"delete from {deleted} where id=:id"), {"id": key})
        assert conn.execute(text("select count(*) from exercise_presentations")).scalar_one() == 0
        assert conn.execute(text("select count(*) from answer_submissions")).scalar_one() == 0


def test_check_schema_refuses_an_empty_database() -> None:
    engine = make_engine("sqlite://")
    with pytest.raises(SchemaOutdated, match="alembic upgrade head"):
        check_schema(engine)


def test_upgrade_from_0002_drops_enrolments_and_adds_courses(tmp_path) -> None:
    from sqlalchemy import inspect

    url = f"sqlite:///{tmp_path / 'u.db'}"
    command.upgrade(alembic_config(url), "0002")
    command.upgrade(alembic_config(url), "head")
    tables = set(inspect(make_engine(url)).get_table_names())
    assert {"courses", "chapters", "authoring_runs", "progress"} <= tables
    assert "enrolments" not in tables
    command.downgrade(alembic_config(url), "0002")
    assert "enrolments" in set(inspect(make_engine(url)).get_table_names())


def test_upgrade_from_0003_adds_document_columns(tmp_path) -> None:
    from sqlalchemy import inspect

    url = f"sqlite:///{tmp_path / 'd.db'}"
    command.upgrade(alembic_config(url), "0003")
    command.upgrade(alembic_config(url), "head")
    inspector = inspect(make_engine(url))
    assert "chapter_uploads" in inspector.get_table_names()
    columns = {c["name"] for c in inspector.get_columns("chapters")}
    assert {"source_kind", "authoring_stage", "pages_done", "page_count"} <= columns
    command.downgrade(alembic_config(url), "0003")
    assert "chapter_uploads" not in inspect(make_engine(url)).get_table_names()


def test_upgrade_from_0005_gives_existing_users_french(tmp_path) -> None:
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'l.db'}"
    command.upgrade(alembic_config(url), "0005")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into users (id, email, name, password_hash, role, created_at) "
                "values ('u1', 'a@x.be', 'Ana', 'h', 'student', '2026-01-01 00:00:00')"
            )
        )
    command.upgrade(alembic_config(url), "head")
    with make_engine(url).connect() as conn:
        assert conn.execute(text("select locale from users where id = 'u1'")).scalar_one() == "fr"
    command.downgrade(alembic_config(url), "0005")
    assert "locale" not in {c["name"] for c in inspect(make_engine(url)).get_columns("users")}
    command.upgrade(alembic_config(url), "head")
    assert "locale" in {c["name"] for c in inspect(make_engine(url)).get_columns("users")}


def test_upgrade_from_0006_leaves_existing_courses_french(tmp_path) -> None:
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'c.db'}"
    command.upgrade(alembic_config(url), "0006")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into users (id, email, name, password_hash, role, locale, created_at) "
                "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "insert into courses (id, user_id, name, subject, created_at, updated_at) "
                "values ('c1', 'u1', 'Maths', 'mathematics', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
    command.upgrade(alembic_config(url), "head")
    with make_engine(url).connect() as conn:
        assert conn.execute(text("select language from courses where id = 'c1'")).scalar_one() == "fr"
    command.downgrade(alembic_config(url), "0006")
    assert "language" not in {c["name"] for c in inspect(make_engine(url)).get_columns("courses")}
    command.upgrade(alembic_config(url), "head")
    assert "language" in {c["name"] for c in inspect(make_engine(url)).get_columns("courses")}


def test_upgrade_from_0007_keeps_every_account_enabled_and_every_course(tmp_path) -> None:
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'e.db'}"
    command.upgrade(alembic_config(url), "0007")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into users (id, email, name, password_hash, role, locale, created_at) "
                "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
                "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
    command.upgrade(alembic_config(url), "head")
    with make_engine(url).connect() as conn:
        assert conn.execute(text("select enabled from users where id = 'u1'")).scalar_one() == 1
        # The upgrade must not rebuild `users`: with foreign keys on, that deletes the courses.
        assert conn.execute(text("select count(*) from courses")).scalar_one() == 1
    command.downgrade(alembic_config(url), "0007")
    assert "enabled" not in {c["name"] for c in inspect(make_engine(url)).get_columns("users")}


def test_upgrade_from_0008_keeps_every_row_and_adds_app_settings(tmp_path) -> None:
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'f.db'}"
    command.upgrade(alembic_config(url), "0008")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into users (id, email, name, password_hash, role, locale, enabled, created_at) "
                "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', 1, '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
                "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
    command.upgrade(alembic_config(url), "head")
    with make_engine(url).connect() as conn:
        assert conn.execute(text("select count(*) from users")).scalar_one() == 1
        assert conn.execute(text("select count(*) from courses")).scalar_one() == 1
        assert conn.execute(text("select count(*) from app_settings")).scalar_one() == 0
    assert {c["name"] for c in inspect(make_engine(url)).get_columns("app_settings")} == {
        "key",
        "value",
        "updated_at",
        "updated_by",
    }
    command.downgrade(alembic_config(url), "0008")
    assert "app_settings" not in inspect(make_engine(url)).get_table_names()
    command.upgrade(alembic_config(url), "head")


def test_upgrade_from_0009_carries_voice_usage_into_the_ledger(tmp_path) -> None:
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'g.db'}"
    command.upgrade(alembic_config(url), "0009")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into users (id, email, name, password_hash, role, locale, created_at) "
                "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
                "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
        for session, reason in (("s1", "learner"), ("s2", "error")):
            conn.execute(
                text(
                    "insert into voice_usage (user_id, session_id, reason, duration_s, responses, input_text, "
                    "input_audio, cached_text, cached_audio, output_text, output_audio, cost_estimate_usd, "
                    "created_at) values ('u1', :s, :r, 90, 3, 100, 40, 20, 10, 50, 30, 0.12, "
                    "'2026-02-01 10:00:00')"
                ),
                {"s": session, "r": reason},
            )
    command.upgrade(alembic_config(url), "head")
    with make_engine(url).connect() as conn:
        assert "voice_usage" not in inspect(conn).get_table_names()
        rows = conn.execute(
            text(
                "select correlation_id, role, feature, status, error_code, model, input_tokens, cached_tokens, "
                "output_tokens, input_audio_tokens, output_audio_tokens, audio_seconds, cost_usd, created_at "
                "from ai_usage order by correlation_id"
            )
        ).all()
        assert [tuple(r)[:6] for r in rows] == [
            ("s1", "voice", "voice_session", "ok", None, ""),
            ("s2", "voice", "voice_session", "failed", "voice_error", ""),
        ]
        assert tuple(rows[0])[6:13] == (140, 30, 80, 40, 30, 90.0, None)
        assert str(rows[0][13]).startswith("2026-02-01 10:00:00")
        # The upgrade must not rebuild `users`: with foreign keys on, that deletes the courses.
        assert conn.execute(text("select count(*) from courses")).scalar_one() == 1
    command.downgrade(alembic_config(url), "0009")
    with make_engine(url).connect() as conn:
        assert "ai_usage" not in inspect(conn).get_table_names()
        rows = conn.execute(
            text(
                "select session_id, reason, duration_s, input_text, input_audio, cached_text, output_text, "
                "output_audio from voice_usage order by session_id"
            )
        ).all()
        assert [tuple(r) for r in rows] == [("s1", "learner", 90, 100, 40, 30, 50, 30), ("s2", "error", 90, 100, 40, 30, 50, 30)]
    command.upgrade(alembic_config(url), "head")


def test_the_ledger_follows_the_user_and_forgets_a_deleted_course(tmp_path) -> None:
    from sqlalchemy import text

    url = f"sqlite:///{tmp_path / 'h.db'}"
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into users (id, email, name, password_hash, role, locale, created_at) "
                "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
                "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "insert into ai_usage (created_at, user_id, course_id, role, feature, model, provider, status) "
                "values ('2026-02-01 10:00:00', 'u1', 'c1', 'tutor', 'tutor_turn', 'm', 'h', 'ok')"
            )
        )
    with engine.begin() as conn:
        conn.execute(text("delete from courses where id = 'c1'"))
        assert conn.execute(text("select course_id from ai_usage")).one() == (None,)
        conn.execute(text("delete from users where id = 'u1'"))
        assert conn.execute(text("select count(*) from ai_usage")).scalar_one() == 0


def test_upgrade_from_0011_gives_the_parcours_its_rows_and_downgrade_takes_them_back(tmp_path) -> None:
    """Spec 018: the discussions survive both ways, a live discussion and a live séance coexist on a
    chapter, and the downgrade removes the séances (the older schema has no place for them)."""
    from sqlalchemy import inspect, text
    from sqlalchemy.exc import IntegrityError

    url = f"sqlite:///{tmp_path / 's.db'}"
    command.upgrade(alembic_config(url), "0011")
    engine = make_engine(url)
    row = (
        "insert into conversations (id, user_id, chapter_id, mode, content_version, entries, entry_count, "
        "char_count, state, created_at, updated_at{extra}) values (:id, 'u1', 'ch1', :mode, 1, '[]', 0, 0, :state, "
        "'2026-01-01 00:00:00', '2026-01-01 00:00:00'{values})"
    )
    with engine.begin() as conn:
        conn.execute(text(
            "insert into users (id, email, name, password_hash, role, locale, enabled, created_at) "
            "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', 1, '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
            "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into chapters (id, course_id, position, source_text, section_count, content_version, "
            "authoring_state, source_kind, page_count, pages_done, created_at, updated_at) values ('ch1', 'c1', 1, 'x', "
            "0, 1, 'idle', 'text', 0, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(row.format(extra="", values="")), {"id": "d1", "mode": "discussion", "state": "live"})
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    columns = {c["name"] for c in inspect(engine).get_columns("conversations")}
    assert {"section_id", "card_count"} <= columns
    parcours = row.format(extra=", section_id, card_count", values=", 'suites', 2")
    with engine.begin() as conn:
        assert conn.execute(text("select card_count, section_id from conversations")).one() == (0, None)
        conn.execute(text(parcours), {"id": "p1", "mode": "parcours", "state": "live"})
        conn.execute(text(parcours), {"id": "p2", "mode": "parcours", "state": "closed"})
    with pytest.raises(IntegrityError), engine.begin() as conn:  # one live séance per student and chapter
        conn.execute(text(parcours), {"id": "p3", "mode": "parcours", "state": "live"})
    with pytest.raises(IntegrityError), engine.begin() as conn:  # a révision row names no chapter (spec 020)
        conn.execute(text(parcours), {"id": "r1", "mode": "revision", "state": "closed"})
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from courses")).scalar_one() == 1  # the rebuild deleted nothing
    command.downgrade(alembic_config(url), "0011")
    engine = make_engine(url)
    with engine.connect() as conn:
        assert conn.execute(text("select id from conversations")).scalars().all() == ["d1"]
    assert "section_id" not in {c["name"] for c in inspect(engine).get_columns("conversations")}
    command.upgrade(alembic_config(url), "head")


def test_upgrade_from_0012_gives_every_progress_an_empty_skipped_and_downgrade_keeps_the_rest(tmp_path) -> None:
    """Spec 019: an existing progress has skipped nothing; the downgrade forgets the skips, keeps done and active."""
    from sqlalchemy import inspect, text

    url = f"sqlite:///{tmp_path / 'k.db'}"
    command.upgrade(alembic_config(url), "0012")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "insert into users (id, email, name, password_hash, role, locale, enabled, created_at) "
            "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', 1, '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
            "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into chapters (id, course_id, position, source_text, section_count, content_version, "
            "authoring_state, source_kind, page_count, pages_done, created_at, updated_at) values ('ch1', 'c1', 1, 'x', "
            "3, 1, 'idle', 'text', 0, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into progress (user_id, chapter_id, done, active, updated_at) "
            "values ('u1', 'ch1', '[\"intro\"]', 'exos', '2026-01-01 00:00:00')"
        ))
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    with engine.begin() as conn:
        assert conn.execute(text("select done, active, skipped from progress")).one() == ('["intro"]', "exos", "[]")
        conn.execute(text("update progress set skipped = '[\"bilan\"]'"))
    command.downgrade(alembic_config(url), "0012")
    engine = make_engine(url)
    assert "skipped" not in {c["name"] for c in inspect(engine).get_columns("progress")}
    with engine.connect() as conn:
        assert conn.execute(text("select done, active from progress")).one() == ('["intro"]', "exos")
        assert conn.execute(text("select count(*) from courses")).scalar_one() == 1
    command.upgrade(alembic_config(url), "head")


def test_upgrade_from_0013_gives_revisions_their_rows_and_downgrade_takes_them_back(tmp_path) -> None:
    """Spec 020: the discussions and séances survive both ways; a révision names its course and no chapter, one is
    live per student and course, its results and its ledger rows land; the downgrade removes all three."""
    from sqlalchemy import inspect, text
    from sqlalchemy.exc import IntegrityError

    url = f"sqlite:///{tmp_path / 'r.db'}"
    command.upgrade(alembic_config(url), "0013")
    engine = make_engine(url)
    row = (
        "insert into conversations (id, user_id, chapter_id, mode, content_version, entries, entry_count, "
        "char_count, card_count, state, created_at, updated_at{extra}) values (:id, 'u1', {chapter}, :mode, 1, '[]', "
        "0, 0, 0, :state, '2026-01-01 00:00:00', '2026-01-01 00:00:00'{values})"
    )
    usage = (
        "insert into ai_usage (created_at, user_id, course_id, role, feature, model, provider, status) "
        "values ('2026-02-01 10:00:00', 'u1', 'c1', 'tutor', :feature, 'm', 'h', 'ok')"
    )
    with engine.begin() as conn:
        conn.execute(text(
            "insert into users (id, email, name, password_hash, role, locale, enabled, created_at) "
            "values ('u1', 'a@x.be', 'Ana', 'h', 'student', 'fr', 1, '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into courses (id, user_id, name, subject, language, created_at, updated_at) "
            "values ('c1', 'u1', 'Maths', 'mathematics', 'fr', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "insert into chapters (id, course_id, position, source_text, section_count, content_version, "
            "authoring_state, source_kind, page_count, pages_done, created_at, updated_at) values ('ch1', 'c1', 1, 'x', "
            "3, 1, 'idle', 'text', 0, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        for id_, mode in (("d1", "discussion"), ("p1", "parcours")):
            conn.execute(text(row.format(extra="", chapter="'ch1'", values="")), {"id": id_, "mode": mode, "state": "live"})
        conn.execute(text(usage), {"feature": "tutor_turn"})
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    assert {"course_id", "scope"} <= {c["name"] for c in inspect(engine).get_columns("conversations")}
    revision = row.format(extra=", course_id, scope", chapter="null", values=", 'c1', '[{\"chapter_id\": \"ch1\", \"content_version\": 1}]'")
    with engine.begin() as conn:
        assert conn.execute(text("select id from conversations order by id")).scalars().all() == ["d1", "p1"]
        conn.execute(text(revision), {"id": "r1", "mode": "revision", "state": "live"})
        conn.execute(text(revision), {"id": "r2", "mode": "revision", "state": "closed"})
        conn.execute(text(
            "insert into revision_results (user_id, course_id, chapter_id, section_id, outcome, content_version, "
            "conversation_id, created_at) values ('u1', 'c1', 'ch1', 'intro', 'shaky', 1, 'r1', '2026-02-01 10:00:00')"
        ))
        conn.execute(text(usage), {"feature": "revision_turn"})
    with pytest.raises(IntegrityError), engine.begin() as conn:  # one live révision per student and course
        conn.execute(text(revision), {"id": "r3", "mode": "revision", "state": "live"})
    with pytest.raises(IntegrityError), engine.begin() as conn:  # a révision names no chapter
        conn.execute(text(row.format(extra=", course_id", chapter="'ch1'", values=", 'c1'")), {"id": "r4", "mode": "revision", "state": "closed"})
    with pytest.raises(IntegrityError), engine.begin() as conn:  # a discussion names its chapter, not a course
        conn.execute(text(row.format(extra=", course_id", chapter="null", values=", 'c1'")), {"id": "d2", "mode": "discussion", "state": "closed"})
    with pytest.raises(IntegrityError), engine.begin() as conn:  # three words, no more
        conn.execute(text(
            "insert into revision_results (user_id, course_id, chapter_id, section_id, outcome, content_version, "
            "created_at) values ('u1', 'c1', 'ch1', 'intro', 'perfect', 1, '2026-02-01 10:00:00')"
        ))
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from courses")).scalar_one() == 1  # the rebuilds deleted nothing
        assert conn.execute(text("select count(*) from ai_usage")).scalar_one() == 2
    command.downgrade(alembic_config(url), "0013")
    engine = make_engine(url)
    assert "revision_results" not in inspect(engine).get_table_names()
    assert "course_id" not in {c["name"] for c in inspect(engine).get_columns("conversations")}
    with engine.connect() as conn:
        assert conn.execute(text("select id from conversations order by id")).scalars().all() == ["d1", "p1"]
        assert conn.execute(text("select feature from ai_usage")).scalars().all() == ["tutor_turn"]
    with pytest.raises(IntegrityError), engine.begin() as conn:  # the older schema: a chapter, always
        conn.execute(text(row.format(extra="", chapter="null", values="")), {"id": "d3", "mode": "discussion", "state": "closed"})
    command.upgrade(alembic_config(url), "head")


def test_exercise_results_migration_preserves_0015_data_and_downgrades(tmp_path):
    from sqlalchemy import inspect, text
    url = f"sqlite:///{tmp_path / 'exercise-results.db'}"
    command.upgrade(alembic_config(url), "0015")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text("insert into users (id,email,name,password_hash,role,locale,enabled,created_at) values ('u','a@x.test','A','h','student','fr',1,CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into courses (id,user_id,name,subject,language,created_at,updated_at) values ('c','u','Math','mathematics','fr',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into chapters (id,course_id,position,source_text,section_count,content_version,authoring_state,source_kind,pages_done,page_count,authoring_received_chars,created_at,updated_at) values ('ch','c',1,'',0,1,'idle','text',0,0,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into exercise_presentations (id,user_id,course_id,chapter_id,section_id,mode,content_version,binding,status,created_at) values ('p','u','c','ch','s','revision',1,'{}','material',CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into answer_submissions (id,user_id,presentation_id,request_id,source,answer,verdict,basis,created_at) values ('a','u','p','r','card','1','correct','material',CURRENT_TIMESTAMP)"))
    command.upgrade(alembic_config(url), "head")
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from answer_submissions")).scalar_one() == 1
        assert conn.execute(text("select count(*) from exercise_results")).scalar_one() == 0
    command.downgrade(alembic_config(url), "0015")
    assert "exercise_results" not in inspect(engine).get_table_names()
    assert "exercise_label_overrides" not in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from answer_submissions")).scalar_one() == 1
    command.upgrade(alembic_config(url), "head")


def test_exercise_results_constraints_and_override_uniqueness(repos, db_engine):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    user = repos.users.create("result@example.test", "A", "hash")
    course = repos.courses.create(user.id, "Math", "mathematics", max_courses=30)
    chapter = repos.chapters.create(course.id, "source", max_chapters=40)
    args = {"u": user.id, "c": course.id, "ch": chapter.id}
    with db_engine.begin() as conn:
        conn.execute(text("insert into exercise_presentations (id,user_id,course_id,chapter_id,section_id,mode,content_version,binding,status,created_at) values ('p',:u,:c,:ch,'s','revision',1,'{}','material',CURRENT_TIMESTAMP)"), args)
        conn.execute(text("insert into answer_submissions (id,user_id,presentation_id,request_id,source,answer,verdict,basis,created_at) values ('a',:u,'p','r','card','1','correct','material',CURRENT_TIMESTAMP)"), args)
    stmt = text("insert into exercise_results (submission_id,user_id,course_id,chapter_id,section_id,exercise_ref,kind,verdict,basis,content_version,created_at) values ('a',:u,:c,:ch,'s','6.1.1','number',:verdict,'material',1,CURRENT_TIMESTAMP)")
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(stmt, {**args, "verdict": "undecided"})
    with db_engine.begin() as conn:
        conn.execute(stmt, {**args, "verdict": "correct"})
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(stmt, {**args, "verdict": "correct"})
    repos.exercise_label_overrides.set(user.id, course.id, chapter.id, 1, "6.1.1", True)
    repos.exercise_label_overrides.set(user.id, course.id, chapter.id, 1, "6.1.1", False)
    assert repos.exercise_label_overrides.current(user.id, course.id, {chapter.id: 1}) == {(chapter.id, "6.1.1"): False}
    assert repos.exercise_label_overrides.current(user.id, course.id, {chapter.id: 2}) == {}
    repos.exercise_label_overrides.set(user.id, course.id, chapter.id, 1, "6.1.1", None)
    assert not repos.exercise_label_overrides.current(user.id, course.id, {chapter.id: 1})
    with db_engine.begin() as conn:
        conn.execute(text("delete from answer_submissions where id='a'"))
        assert conn.execute(text("select count(*) from exercise_results")).scalar_one() == 0


def test_chat_submission_migration_preserves_results_and_downgrades(tmp_path):
    from sqlalchemy import inspect, text
    from sqlalchemy.exc import IntegrityError

    url = f"sqlite:///{tmp_path / 'chat-submissions.db'}"
    command.upgrade(alembic_config(url), "0016")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text("insert into users (id,email,name,password_hash,role,locale,enabled,created_at) values ('u','a@x.test','A','h','student','fr',1,CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into courses (id,user_id,name,subject,language,created_at,updated_at) values ('c','u','Math','mathematics','fr',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into chapters (id,course_id,position,source_text,section_count,content_version,authoring_state,source_kind,pages_done,page_count,authoring_received_chars,created_at,updated_at) values ('ch','c',1,'',0,1,'idle','text',0,0,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into exercise_presentations (id,user_id,course_id,chapter_id,section_id,mode,content_version,binding,status,created_at) values ('p','u','c','ch','s','revision',1,'{}','material',CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into answer_submissions (id,user_id,presentation_id,request_id,source,answer,verdict,basis,created_at) values ('a','u','p','r','card','1','correct','material',CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into exercise_results (submission_id,user_id,course_id,chapter_id,section_id,exercise_ref,kind,verdict,basis,content_version,created_at) values ('a','u','c','ch','s','1','number','correct','material',1,CURRENT_TIMESTAMP)"))
    command.upgrade(alembic_config(url), "0017")
    with engine.begin() as conn:
        assert conn.execute(text("select submission_id from exercise_results")).scalars().all() == ["a"]
        assert conn.execute(text("select message_id from answer_submissions where id='a'")).scalar_one() is None
        conn.execute(text("insert into answer_submissions (id,user_id,presentation_id,request_id,source,message_id,answer,verdict,basis,created_at) values ('b','u','p','r2','chat','m','2','correct','material',CURRENT_TIMESTAMP)"))
        conn.execute(text("insert into exercise_results (submission_id,user_id,course_id,chapter_id,section_id,exercise_ref,kind,verdict,basis,content_version,created_at) values ('b','u','c','ch','s','1','number','correct','material',1,CURRENT_TIMESTAMP)"))
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("update answer_submissions set message_id=:value where id='b'"), {"value": "x" * 65})
    command.downgrade(alembic_config(url), "0016")
    assert "message_id" not in {c["name"] for c in inspect(engine).get_columns("answer_submissions")}
    with engine.connect() as conn:
        assert conn.execute(text("select id from answer_submissions")).scalars().all() == ["a"]
        assert conn.execute(text("select submission_id from exercise_results")).scalars().all() == ["a"]
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("update answer_submissions set source='chat' where id='a'"))
    command.upgrade(alembic_config(url), "0017")
    with engine.connect() as conn:
        assert conn.execute(text("select submission_id from exercise_results")).scalars().all() == ["a"]


def test_head_upgrade_tolerates_existing_foreign_key_violation(tmp_path):
    from sqlalchemy import text

    url = f"sqlite:///{tmp_path / 'existing-orphan.db'}"
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.execute(text("insert into exercise_presentations (id,user_id,course_id,chapter_id,section_id,mode,content_version,binding,status,created_at) values ('orphan','u','c','ch','s','parcours',1,'{}','material',CURRENT_TIMESTAMP)"))
        conn.commit()
    command.upgrade(alembic_config(url), "head")
    with engine.connect() as conn:
        assert conn.execute(text("select id from exercise_presentations")).scalars().all() == ["orphan"]
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()


def test_new_foreign_key_violation_rolls_back_migration(tmp_path, monkeypatch):
    from sqlalchemy import inspect, text
    from app.db.schema import current_revision

    url = f"sqlite:///{tmp_path / 'new-orphan.db'}"
    command.upgrade(alembic_config(url), "0016")
    engine = make_engine(url)
    original = MigrationContext.run_migrations

    def add_orphan(self, **kwargs):
        original(self, **kwargs)
        self.connection.execute(text("insert into exercise_presentations (id,user_id,course_id,chapter_id,section_id,mode,content_version,binding,status,created_at) values ('orphan','u','c','ch','s','parcours',1,'{}','material',CURRENT_TIMESTAMP)"))

    monkeypatch.setattr(MigrationContext, "run_migrations", add_orphan)
    with pytest.raises(RuntimeError, match="introduced foreign key violations"):
        command.upgrade(alembic_config(url), "head")
    assert current_revision(engine) == "0016"
    assert "message_id" not in {column["name"] for column in inspect(engine).get_columns("answer_submissions")}
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from exercise_presentations")).scalar_one() == 0
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
