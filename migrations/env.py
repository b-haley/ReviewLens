from pathlib import Path

from alembic import context
from sqlalchemy import inspect

from reviewlens.config.loader import load_settings
from reviewlens.storage.database import create_migration_engine
from reviewlens.storage.models.schema import metadata

config = context.config
root = Path(config.config_file_name or "alembic.ini").resolve().parent
requested = context.get_x_argument(as_dictionary=True).get("target", "main")
if requested not in ("main", "test"):
    raise RuntimeError("Use -x target=main or -x target=test")
if context.is_offline_mode():
    raise RuntimeError("Offline migration generation is not enabled")
engine = create_migration_engine(root, requested)
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
            # Only run when version table exists (downgrade to base may remove it).
            if inspect(connection).has_table("alembic_version"):
                settings = load_settings(root).database
                role = settings.test_user if requested == "test" else settings.user
                quoted_role = connection.dialect.identifier_preparer.quote(role)
                connection.exec_driver_sql(
                    f"REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {quoted_role}"
                )
finally:
    engine.dispose()
