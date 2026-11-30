"""Alembic environment: the URL comes from app settings unless overridden."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

from app.db.base import Base, make_engine
from app.db import models  # noqa: F401 - registers the tables on Base.metadata

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

if not config.get_main_option("sqlalchemy.url"):
    from app.config import get_settings

    config.set_main_option("sqlalchemy.url", get_settings().database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is None:
        # Through make_engine so a fresh clone gets its data/ directory created.
        engine = make_engine(config.get_main_option("sqlalchemy.url"))
        with engine.connect() as connection:
            _run(connection)
    else:
        _run(connectable)


def _run(connection) -> None:  # noqa: ANN001
    # SQLite batch migrations rebuild tables. Foreign-key cascades on DROP TABLE
    # would erase dependent rows during the copy; validate them after the rebuild.
    sqlite = connection.dialect.name == "sqlite"
    if sqlite:
        existing = set(connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall())
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
    try:
        if sqlite:
            # SQLite's driver does not begin a transaction for DDL by default.
            # Include batch rebuilds and the revision update in the rollback.
            connection.exec_driver_sql("BEGIN")
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
            if sqlite:
                violations = set(connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall())
                if violations - existing:
                    raise RuntimeError("migration introduced foreign key violations")
        if sqlite:
            connection.commit()
    finally:
        if sqlite:
            if connection.in_transaction():
                connection.rollback()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
