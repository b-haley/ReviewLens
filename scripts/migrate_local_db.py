"""Upgrade a local database, guarding previously configured main databases."""

import argparse
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from reviewlens.config.loader import load_settings
from reviewlens.storage.database import Target, create_migration_engine


def upgrade(root: Path, target: Target, *, migrate_existing: bool = False) -> None:
    settings = load_settings(root).database
    expected = settings.test_name if target == "test" else settings.name
    config = Config(str(root / "alembic.ini"), cmd_opts=argparse.Namespace(x=[f"target={target}"]))
    heads = set(ScriptDirectory.from_config(config).get_heads())
    engine = create_migration_engine(root, target)
    try:
        with engine.connect() as connection:
            actual = connection.execute(text("SELECT current_database()")).scalar_one()
            if actual != expected:
                raise RuntimeError("The connected database is not the selected database.")
            current = set(MigrationContext.configure(connection).get_current_heads())
            tables = set(inspect(connection).get_table_names()) - {"alembic_version"}
    finally:
        engine.dispose()
    if current == heads:
        print(f"DB {target}: schema is up to date.")
        return
    if not current and tables:
        raise RuntimeError("The database contains unversioned tables. Automatic upgrade was stopped.")
    if target == "main" and current and not migrate_existing:
        raise RuntimeError("Existing main database needs an upgrade. Back it up and rerun setup.ps1 -MigrateExisting.")
    command.upgrade(config, "head")
    engine = create_migration_engine(root, target)
    try:
        with engine.connect() as connection:
            applied = set(MigrationContext.configure(connection).get_current_heads())
            if applied != heads:
                raise RuntimeError(f"DB {target}: migration did not reach expected head.")
    finally:
        engine.dispose()
    print(f"DB {target}: migrations applied.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, choices=("main", "test"))
    parser.add_argument("--migrate-existing", action="store_true")
    args = parser.parse_args()
    upgrade(Path(__file__).resolve().parents[1], args.target, migrate_existing=args.migrate_existing)
