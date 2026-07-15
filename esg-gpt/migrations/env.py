"""Alembic environment. Fase 1.2 (IMPLEMENTATION_PLAN.md).

Reads DATABASE_URL from the environment (see .env.example) rather than
alembic.ini, so dev/CI/prod never need a checked-in connection string.
Target metadata: TODO — wire to SQLAlchemy Base once src/models/db.py
(ORM tables: users, audit_log, indicator_catalog, api_cache,
data_snapshots, prompt_versions, analysis_queue) exists.
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", os.environ.get("DATABASE_URL", ""))

target_metadata = None  # TODO Fase 1: src/models/db.py Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url, target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
