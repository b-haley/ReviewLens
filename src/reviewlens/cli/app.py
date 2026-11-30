from pathlib import Path
from typing import Annotated

import typer

from reviewlens.cli.database import app as database_app
from reviewlens.cli.doctor import run_doctor
from reviewlens.domain.exceptions import ConfigurationError

app = typer.Typer(no_args_is_help=True, add_completion=False)
app.add_typer(database_app, name="db")


@app.callback()
def main() -> None:
    """ReviewLens command-line interface."""


@app.command()
def doctor(root: Annotated[Path, typer.Option("--root", help="Project directory")] = Path(".")) -> None:
    """Check configuration and core without database or network access."""
    try:
        run_doctor(root)
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except (RuntimeError, OSError):
        typer.echo("CORE ERROR: local diagnostic failed", err=True)
        raise typer.Exit(1) from None
