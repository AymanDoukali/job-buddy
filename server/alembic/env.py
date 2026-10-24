from logging.config import fileConfig

from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  (register tables on Base.metadata)
from alembic import context
from app.config import settings
from app.db import Base

config = context.config

if config.config_file_name is not None:
    # Keep uvicorn/app loggers alive when migrations run inside the server process.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def get_url() -> str:
    # Tests (or a one-off CLI run) may override via -x / set_main_option.
    override = config.get_main_option("sqlalchemy.url")
    if override and not override.startswith("driver://"):
        return override
    return settings.db_url


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(get_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite needs batch mode for ALTERs
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
