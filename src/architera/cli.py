"""Command-line interface for ArchItera."""

import subprocess
from pathlib import Path
from typing import Annotated

import typer

from architera.repository.resolver import resolve_repository
from architera.scanners.repository import scan_repository

app = typer.Typer(
    name="architera",
    help="AI-powered continuous software modernization.",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """Analyze and continuously modernize software repositories."""


@app.command()
def scan(
    source: Annotated[
        str,
        typer.Argument(
            help="Local repository path or remote Git URL.",
        ),
    ],
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Directory for generated snapshots.",
        ),
    ] = Path(".architera"),
) -> None:
    """Scan a repository and generate a structured JSON snapshot."""
    typer.echo(f"Resolving repository: {source}")

    try:
        with resolve_repository(source) as root:
            typer.echo(f"Scanning repository: {root.name}")

            snapshot = scan_repository(root)

        output.mkdir(parents=True, exist_ok=True)

        snapshot_path = output / f"{snapshot.repository_name}-snapshot.json"

        snapshot_path.write_text(
            snapshot.model_dump_json(indent=2),
            encoding="utf-8",
        )

    except (
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
    ) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1) from error

    typer.echo("")
    typer.echo("Scan completed successfully.")
    typer.echo(f"Repository: {snapshot.repository_name}")
    typer.echo(f"Files: {len(snapshot.files)}")

    technologies = ", ".join(technology.name for technology in snapshot.technologies)

    typer.echo(f"Technologies: {technologies or 'Unknown'}")

    if snapshot.android is not None:
        typer.echo(f"Android modules: {len(snapshot.android.modules)}")
        typer.echo(f"Android warnings: {len(snapshot.android.warnings)}")

    typer.echo(f"Warnings: {len(snapshot.warnings)}")
    typer.echo(f"Snapshot saved: {snapshot_path.resolve()}")


if __name__ == "__main__":
    app()
