"""Command line entry point. The make and status commands arrive in Phase 1."""

from __future__ import annotations

import typer

from symposium import SCHEMA_VERSION, __version__

app = typer.Typer(help="Symposium: turn a topic into a sourced two-host podcast.", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the package and schema version."""
    typer.echo(f"symposium {__version__} (schema version {SCHEMA_VERSION})")


@app.command()
def make(topic: str, fake_llm: bool = typer.Option(False, "--fake-llm"), system: str = "D") -> None:
    """Make an episode about TOPIC (implemented in Phase 1)."""
    typer.echo("Not implemented yet: the walking skeleton is built in Phase 1.", err=True)
    raise typer.Exit(code=2)


if __name__ == "__main__":
    app()
