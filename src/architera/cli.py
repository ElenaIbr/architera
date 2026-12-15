"""Command-line interface for ArchItera."""

import logging
import os
import shlex
import subprocess
import sys
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from architera.export.scoped_exporter import ScopedReportExporter
from architera.llm.factory import LLMConfigurationError, create_llm, load_settings
from architera.models.planning.request import ModernizationRequest
from architera.repository.resolver import RepositoryURLError, resolve_repository, validate_source
from architera.scanners.repository import scan_repository
from architera.workflow.checkpoint import RecoveryError, check_path, locked_directory
from architera.workflow.progress import STAGES, RichProgressHandler, stage
from architera.workflow.recovery import RunFailure, RunMetadata, execute, load_run

# Configure the main command-line application.
app = typer.Typer(
    name="architera",
    help=(
        "AI-powered continuous software modernization framework. "
        "Analyze existing codebases, identify architectural problems, "
        "build incremental modernization roadmaps, and generate "
        "evidence-grounded engineering tickets for human review."
    ),
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def main() -> None:
    """Entry point for the ArchItera command-line application."""


def _progress_handler(command: str) -> logging.Handler:
    subtitle = "Repository scan" if command == "scan" else "Scoped modernization"
    if (
        sys.stdout.isatty()
        and sys.stderr.isatty()
        and "NO_COLOR" not in os.environ
        and "CI" not in os.environ
        and os.environ.get("TERM") not in {"dumb", "unknown"}
    ):
        console = Console(stderr=True, markup=False, highlight=False)
        if console.is_interactive:
            console.rule(
                Text.assemble(("ArchItera", "bold cyan"), ("  /  " + subtitle, "dim")),
                align="left",
                style="dim cyan",
            )
            return RichProgressHandler(console)
    typer.echo(f"ArchItera | {subtitle}", err=True)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    return handler


def _with_progress(command):
    """Keep stderr logging local to this CLI invocation."""

    @wraps(command)
    def wrapped(*args, **kwargs):
        logger = logging.getLogger("architera.workflow.progress")
        level, propagate = logger.level, logger.propagate
        handler = _progress_handler(command.__name__)
        logger.setLevel(logging.DEBUG if kwargs.get("debug") else logging.INFO)
        logger.propagate = False
        logger.addHandler(handler)
        try:
            logger.debug("event=progress_enabled")
            return command(*args, **kwargs)
        finally:
            logger.removeHandler(handler)
            handler.close()
            logger.setLevel(level)
            logger.propagate = propagate

    return wrapped


@app.command()
@_with_progress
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
            with stage("scan_repository") as metrics:
                snapshot = scan_repository(root)
                metrics["files"] = len(snapshot.files)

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
@_with_progress
def run(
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
            help="Directory for modernization reports.",
        ),
    ] = Path(".architera"),
    focus: Annotated[
        str | None,
        typer.Option(
            "--focus",
            help="Feature, module, or architecture area to modernize.",
        ),
    ] = None,
    goal: Annotated[
        str | None,
        typer.Option(
            "--goal",
            help="Desired modernization outcome.",
        ),
    ] = None,
    max_tickets: Annotated[
        int,
        typer.Option(
            "--max-tickets",
            min=1,
            help="Maximum number of tickets in the iteration.",
        ),
    ] = 5,
    max_revisions: Annotated[
        int,
        typer.Option(
            "--max-revisions",
            min=0,
            help="Global budget for ticket revision attempts.",
        ),
    ] = 2,
    allow_structural_summary: Annotated[
        bool,
        typer.Option(
            "--allow-structural-summary",
            help="Send repository-wide structure counts, path and line hints to the LLM.",
        ),
    ] = False,
    allow_source_access: Annotated[
        bool,
        typer.Option(
            "--allow-source-access",
            help=(
                "Permit reading source files within resolved scope "
                "and sending selected snippets to the configured LLM."
            ),
        ),
    ] = False,
    allow_supporting_changes: Annotated[
        bool,
        typer.Option(
            "--allow-supporting-changes/--no-supporting-changes",
            help="Allow related components in the modernization scope.",
        ),
    ] = True,
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            help="Display sanitized diagnostics.",
        ),
    ] = False,
) -> None:
    """Run scoped, evidence-grounded modernization."""

    typer.echo("Repository metadata is sent to the configured LLM.")

    request = ModernizationRequest(
        focus=focus,
        goal=goal,
        max_tickets=max_tickets,
        allow_supporting_changes=allow_supporting_changes,
    )

    typer.echo(f"Maximum tickets: {request.max_tickets}")
    typer.echo(f"Maximum revisions: {max_revisions}")
    typer.echo(f"Supporting changes: {allow_supporting_changes}")
    typer.echo(f"Source access: {allow_source_access}")

    if allow_structural_summary:
        typer.echo("Repository-wide structural summaries will be sent to the configured LLM.")
    if allow_source_access:
        typer.echo("Selected source snippets may be transmitted to the configured LLM provider.")
    else:
        typer.echo(
            "Source investigation is disabled. Only planning and draft generation are available."
        )

    with _errors(debug):
        validate_source(source)
        settings = load_settings()
        llm = create_llm(settings)
        output = check_path(output)
        with resolve_repository(source) as root:
            with stage("scan_repository") as metrics:
                snapshot = scan_repository(root)
                metrics["files"] = len(snapshot.files)
            run_info = RunMetadata.create(
                source,
                root,
                snapshot,
                settings,
                request,
                allow_source_access,
                allow_structural_summary,
                max_revisions,
            )
            name = snapshot.repository_name
            if not name or Path(name).name != name or name in {".", ".."}:
                raise RecoveryError("Invalid repository name.")
            directory = check_path(output / name / run_info.run_id)
            directory.mkdir(parents=True, mode=0o700, exist_ok=False)
            with locked_directory(directory):
                _execute(directory, root, run_info, snapshot, settings, llm, resume=False)


@app.command()
@_with_progress
def resume(
    run_directory: Path,
    allow_source_access: Annotated[bool, typer.Option("--allow-source-access")] = False,
    allow_structural_summary: Annotated[bool, typer.Option("--allow-structural-summary")] = False,
    debug: Annotated[bool, typer.Option("--debug")] = False,
) -> None:
    """Continue an unfinished run with the original permissions and model."""
    with _errors(debug):
        settings = load_settings()
        with locked_directory(run_directory) as directory:
            info, snapshot = load_run(
                directory, settings, allow_source_access, allow_structural_summary
            )
            llm = create_llm(settings)
            with resolve_repository(
                info.source, revision=info.commit_sha if info.remote else None
            ) as root:
                info.verify_repository(root, directory)
                _execute(directory, root, info, snapshot, settings, llm, resume=True)


@contextmanager
def _errors(debug):
    try:
        yield
    except typer.Exit:
        raise
    except (LLMConfigurationError, RepositoryURLError, RecoveryError) as error:
        typer.echo(f"Error: {error}", err=True)
    except Exception as error:
        typer.echo("Workflow failed. Check repository access and checkpoint storage.", err=True)
        if debug:
            typer.echo(f"DEBUG {type(error).__name__}", err=True)
    else:
        return
    raise typer.Exit(1) from None


def _execute(output_dir, root, info, snapshot, settings, llm, *, resume):
    typer.echo(f"Run directory: {output_dir}")
    max_revisions = info.max_revisions
    try:
        state, exported_files = execute(
            output_dir, root, info, snapshot, settings, llm, ScopedReportExporter(), resume=resume
        )
    except RunFailure as error:
        failure = error.failure
        label = STAGES.get(error.stage, "Initialization")
        status = f" (HTTP {failure.status})" if failure.status else ""
        typer.echo(f"Workflow failed: {failure.category}{status} during {label}.", err=True)
        typer.echo(
            "Retries exhausted." if failure.exhausted else "Retries not exhausted.", err=True
        )
        hint = {
            "authentication": "Check the selected provider's API key and permissions.",
            "model": "Check model availability and access for your account.",
            "quota": "Check the provider's quota and billing settings.",
            "invalid_request": "Check model support for structured output and tool calls.",
            "checkpoint": "Check private storage, permissions and available space.",
            "rate_limit": "Wait for the provider's rate limit to reset.",
            "timeout": "Check connectivity and LLM_TIMEOUT.",
            "network": "Check connectivity to the configured provider.",
            "unavailable": "Wait for the provider to become available.",
        }.get(failure.category)
        if hint:
            typer.echo(hint, err=True)
        if error.recoverable:
            command = ["architera", "resume", str(output_dir)]
            if info.source_access_enabled:
                command.append("--allow-source-access")
            if info.structural_summary_enabled:
                command.append("--allow-structural-summary")
            typer.echo("Resume saved stages with " + shlex.join(command), err=True)
        else:
            typer.echo("No usable checkpoint.", err=True)
        typer.echo("Use --debug for sanitized diagnostics.", err=True)
        raise typer.Exit(130 if failure.category == "interrupted" else 1) from None
    typer.echo("")
    typer.echo("--- Modernization Summary ---")
    typer.echo(f"Repository: {snapshot.repository_name}")
    typer.echo(f"Status: {state['status']}")
    typer.echo(f"Revisions: {state['revision_count']}/{max_revisions}")

    reason = state.get("termination_reason")

    if reason:
        typer.echo(f"Reason: {reason}")

    analysis = state.get("analysis")

    if analysis is not None:
        typer.echo(f"Architecture areas assessed: {len(analysis.area_assessments)}")

        typer.echo(f"Findings: {len(analysis.findings)}")

    roadmap = state.get("roadmap")

    if roadmap is not None:
        initiative_count = sum(len(phase.initiatives) for phase in roadmap.phases)

        typer.echo(f"Roadmap phases: {len(roadmap.phases)}")
        typer.echo(f"Global initiatives: {initiative_count}")

    scope = state.get("scope")

    if scope is not None:
        typer.echo(f"Resolved scope: {scope.name}")
        typer.echo(f"Scope status: {scope.status}")

    plan = state.get("plan")

    if plan is not None:
        typer.echo(f"Planned changes: {len(plan.changes)}")

    draft_batch = state.get("draft_batch")

    if draft_batch is not None:
        typer.echo(f"Draft tickets: {draft_batch.ticket_count}")

    typer.echo(f"Investigated tickets: {len(state['investigations'])}")

    typer.echo(f"Refined tickets: {len(state['refined_tickets'])}")

    evaluations = state["individual_evaluations"]

    passed_count = sum(evaluation.passed for evaluation in evaluations.values())

    typer.echo(f"Individual evaluations passed: {passed_count}/{len(evaluations)}")

    batch_evaluation = state.get("batch_evaluation")

    if batch_evaluation is not None:
        typer.echo(f"Batch evaluation passed: {batch_evaluation.passed}")

        typer.echo(f"Blocking errors: {batch_evaluation.error_count}")

        typer.echo(f"Warnings: {batch_evaluation.warning_count}")

    typer.echo("")
    typer.echo("--- Exported Reports ---")

    for path in exported_files:
        typer.echo(f"  {path.name}")

    typer.echo("")
    typer.echo(f"Reports directory: {output_dir.resolve()}")

    if state["status"] == "ready_for_review":
        typer.echo("Tickets are ready for human review.")

        typer.echo("No source code changes have been performed.")

    elif state["status"] == "no_actionable_changes":
        typer.echo("No actionable modernization changes identified.")

    elif state["status"] == "source_access_required":
        typer.echo(
            "Planning completed. Source investigation requires --allow-source-access.",
            err=True,
        )

        raise typer.Exit(code=2)

    else:
        typer.echo(
            "Modernization requires further investigation or manual review.",
            err=True,
        )

        raise typer.Exit(code=2)


if __name__ == "__main__":
    app()
