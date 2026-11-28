from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import models  # noqa: F401  (populates Base.metadata)
from config import get_settings, require
from database import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

EXCLUDED_TABLES = {"posts"}
EXCLUDED_SEQUENCES = {"posts_id_seq"}


def include_object(obj, name, type_, reflected, compare_to):
    # The legacy `posts` table is not managed by Alembic.
    if type_ == "table" and name in EXCLUDED_TABLES:
        return False
    if type_ == "sequence" and name in EXCLUDED_SEQUENCES:
        return False
    return True


def get_url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    settings = get_settings()
    if context.get_x_argument(as_dictionary=True).get("db") == "test":
        return require(settings.test_database_url, "TEST_DATABASE_URL")
    return require(settings.database_url, "DATABASE_URL")


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(get_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
