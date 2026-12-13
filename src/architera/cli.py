"""Command-line interface for ArchItera."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import typer

from architera.export.exporter import ReportExporter
from architera.llm.factory import LLMConfigurationError
from architera.repository.resolver import RepositoryURLError, resolve_repository
from architera.scanners.repository import scan_repository

app = typer.Typer(
    name="architera",
    help="AI-powered continuous software modernization.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def main() -> None:
    """Analyze and continuously modernize software repositories."""


@app.command()
def scan(
    source: Annotated[
        str,
        typer.Argument(help="Local repository path or remote Git URL."),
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
    typer.echo("Resolving repository...")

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


@app.command()
def run(
    source: Annotated[
        str,
        typer.Argument(help="Local repository path or remote Git URL."),
    ],
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Directory for modernization reports.",
        ),
    ] = Path(".architera"),
    max_revisions: Annotated[
        int,
        typer.Option(
            "--max-revisions",
            min=0,
            help="Maximum number of ticket revision attempts.",
        ),
    ] = 2,
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            help="Display detailed exception tracebacks.",
        ),
    ] = False,
) -> None:
    """Run the complete AI-powered modernization workflow."""

    typer.echo("Starting ArchItera modernization workflow.")
    typer.echo("Resolving repository...")

    try:
        from architera.workflow.graph import ModernizationWorkflow

        with resolve_repository(source) as root:
            typer.echo(f"Scanning repository: {root.name}")
            snapshot = scan_repository(root)

        typer.echo(f"Files discovered: {len(snapshot.files)}")
        typer.echo(f"Maximum revisions: {max_revisions}")

        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

        run_id = f"{timestamp}-{uuid4().hex[:8]}"

        output_dir = output / snapshot.repository_name / run_id

        output_dir.mkdir(parents=True, exist_ok=False)

        # Preserve the snapshot even if the AI workflow fails.
        snapshot_path = output_dir / "snapshot.json"

        snapshot_path.write_text(
            snapshot.model_dump_json(indent=2),
            encoding="utf-8",
        )

        typer.echo(f"Snapshot saved: {snapshot_path.resolve()}")
        typer.echo("")
        typer.echo("Running AI modernization workflow...")

        workflow = ModernizationWorkflow()

        state = workflow.run(
            snapshot=snapshot,
            max_revisions=max_revisions,
        )

        typer.echo("Exporting modernization reports...")

        exporter = ReportExporter()

        exported_files = exporter.export(
            state=state,
            output_dir=output_dir,
        )

    except (LLMConfigurationError, RepositoryURLError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1) from None
    except Exception as error:
        typer.echo(
            f"Workflow failed: {type(error).__name__}",
            err=True,
        )

        if debug:
            raise

        typer.echo(
            "Run again with --debug to display detailed error information.",
            err=True,
        )

        raise typer.Exit(code=1) from error

    typer.echo("")
    typer.echo("--- Modernization Summary ---")
    typer.echo(f"Repository: {snapshot.repository_name}")
    typer.echo(f"Status: {state['status']}")
    typer.echo(f"Revisions: {state['revision_count']}")

    analysis = state.get("analysis")

    if analysis is not None:
        typer.echo(f"Architecture areas assessed: {len(analysis.area_assessments)}")
        typer.echo(f"Findings: {len(analysis.findings)}")

    roadmap = state.get("roadmap")

    if roadmap is not None:
        initiative_count = sum(len(phase.initiatives) for phase in roadmap.phases)

        typer.echo(f"Roadmap phases: {len(roadmap.phases)}")
        typer.echo(f"Initiatives: {initiative_count}")
        typer.echo(f"Roadmap coverage areas: {len(roadmap.coverage)}")

    initiative = state.get("selected_initiative")

    if initiative is not None:
        typer.echo(f"Selected initiative: {initiative.title}")

    batch = state.get("ticket_batch")

    if batch is not None:
        typer.echo(f"Generated tickets: {len(batch.tickets)}")

    evaluation = state.get("evaluation")

    if evaluation is not None:
        typer.echo(f"Evaluation passed: {evaluation.passed}")
        typer.echo(f"Blocking errors: {evaluation.error_count}")
        typer.echo(f"Warnings: {evaluation.warning_count}")

    typer.echo("")
    typer.echo("--- Exported Reports ---")

    for path in exported_files:
        typer.echo(f"  {path.name}")

    typer.echo("")
    typer.echo(f"Reports directory: {output_dir.resolve()}")

    if state["status"] == "revision_limit_reached":
        typer.echo(
            "Automatic validation failed. Manual review and corrections are required.",
            err=True,
        )
        raise typer.Exit(code=2)

    if state["status"] == "ready_for_review":
        typer.echo("Tickets are ready for human review.")

    if state["status"] == "no_actionable_initiatives":
        typer.echo("No actionable modernization initiatives.")


if __name__ == "__main__":
    app()
