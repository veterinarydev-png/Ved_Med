import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import normalize_database_url
from app.database import Base
from app import models  # noqa: F401 — registers metadata

config = context.config
# Explicit environment credentials are authoritative in production/CI. When
# absent, preserve the URL supplied by the caller's Alembic Config (including
# isolated per-test SQLite databases and admin maintenance commands).
migration_url = (
    os.getenv("VETMED_MIGRATION_DATABASE_URL")
    or os.getenv("VETMED_DATABASE_URL")
    or config.get_main_option("sqlalchemy.url")
)
if not migration_url:
    raise RuntimeError("Alembic database URL is not configured")
migration_url = normalize_database_url(migration_url)
config.set_main_option("sqlalchemy.url", migration_url.replace("%", "%%"))
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(url=migration_url, target_metadata=target_metadata, literal_binds=True, compare_type=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
