from pathlib import Path
from typing import Literal

from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from reviewlens.config.loader import load_secrets, load_settings
from reviewlens.domain.exceptions import ConfigurationError

Target = Literal["main", "test"]


def database_url(root: Path, *, target: Target = "main", migration: bool = False) -> URL:
    config = load_settings(root).database
    secrets = load_secrets(root)
    if target not in ("main", "test"):
        raise ConfigurationError("Invalid database target")
    if target == "test":
        port, name = config.test_port, config.test_name
        user = config.test_migration_user if migration else config.test_user
        password = secrets.test_db_migration_password if migration else secrets.test_db_password
    else:
        port, name = config.port, config.name
        user = config.migration_user if migration else config.user
        password = secrets.db_migration_password if migration else secrets.db_password
    if password is None or not password.get_secret_value().strip():
        raise ConfigurationError("Database password missing; configure .env")
    return URL.create("postgresql+psycopg", username=user,
                      password=password.get_secret_value(), host=config.host,
                      port=port, database=name)


def create_database_engine(root: Path, *, target: Target = "main") -> AsyncEngine:
    config = load_settings(root).database
    return create_async_engine(database_url(root, target=target), pool_pre_ping=True,
                               pool_size=config.pool_size, max_overflow=config.max_overflow,
                               pool_timeout=config.pool_timeout_seconds, hide_parameters=True,
                               connect_args={"connect_timeout": config.connect_timeout_seconds})


def create_migration_engine(root: Path, target: Target) -> Engine:
    from sqlalchemy.pool import NullPool

    config = load_settings(root).database
    return create_engine(database_url(root, target=target, migration=True), poolclass=NullPool,
                         hide_parameters=True,
                         connect_args={"connect_timeout": config.connect_timeout_seconds})
