import asyncio
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from reviewlens.config.loader import load_secrets, load_settings
from reviewlens.domain.exceptions import ConfigurationError

app = typer.Typer(no_args_is_help=True)


@app.command()
def preflight(root: Annotated[Path, typer.Option("--root")] = Path("."),
              test: Annotated[bool, typer.Option("--test")] = False) -> None:
    """Validate database configuration and credentials without connecting."""
    try:
        load_settings(root)
        secrets = load_secrets(root)
        selected = ((secrets.test_db_password, secrets.test_db_migration_password,
                     secrets.test_db_admin_password) if test else
                    (secrets.db_password, secrets.db_migration_password, secrets.db_admin_password))
        values = [item.get_secret_value() for item in selected if item is not None]
        if len(values) != 3 or any(not value.strip() for value in values) or len(set(values)) != 3:
            raise ConfigurationError("Set three distinct non-empty passwords in .env")
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except (ValidationError, OSError):
        typer.echo("CONFIG ERROR: database credentials could not be read", err=True)
        raise typer.Exit(2) from None
    typer.echo("DB CONFIG OK")


@app.command()
def smoke(root: Annotated[Path, typer.Option("--root")] = Path("."),
          test: Annotated[bool, typer.Option("--test")] = False) -> None:
    """Verify PostgreSQL, pgvector, upserts, revisions and rollback."""
    from sqlalchemy.exc import OperationalError, SQLAlchemyError

    from reviewlens.storage.smoke import smoke_database

    try:
        asyncio.run(
    smoke_database(root, "test" if test else "main"),
    loop_factory=asyncio.SelectorEventLoop,)
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except OperationalError:
        typer.echo("DB ERROR: connection failed; check Docker, credentials and port", err=True)
        raise typer.Exit(3) from None
    except (SQLAlchemyError, RuntimeError, ValueError):
        typer.echo("DB ERROR: smoke failed; verify migrations, role grants and schema", err=True)
        raise typer.Exit(1) from None
    typer.echo("POSTGRES OK")
    typer.echo("PGVECTOR OK")
    typer.echo("UPSERT AND REVISIONS OK")
    typer.echo("CACHE CHECKPOINT OK")
    typer.echo("ROLLBACK OK")
    typer.echo("DB SMOKE OK")
