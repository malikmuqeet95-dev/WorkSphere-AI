"""Alembic uses the application's synchronous PostgreSQL engine."""

from alembic import context
from app.db.base import Base
from app.db.migration_support import project_engine
from app.models.registry import ALL_MODELS

assert ALL_MODELS
target_metadata = Base.metadata


def run_online(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    supplied = context.config.attributes.get("connection")
    if supplied is not None:
        run_online(supplied)
    else:
        with project_engine().connect() as connection:
            if connection.dialect.default_schema_name != "public":
                raise RuntimeError("Expected PostgreSQL default schema public")
            run_online(connection)
