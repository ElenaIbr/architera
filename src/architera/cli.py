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
from architera.export.strategic_exporter import StrategicReportExporter
from architera.export.usage import summary as usage_summary
from architera.knowledge.cli import app as knowledge_app
from architera.knowledge.context import KnowledgeUnavailable, retrieve_knowledge
from architera.llm.factory import LLMConfigurationError, create_llm, load_settings
from architera.models.planning.request import ModernizationRequest
from architera.repository.resolver import RepositoryURLError, resolve_repository, validate_source
from architera.scanners.repository import scan_repository
from architera.workflow.checkpoint import RecoveryError, check_path, locked_directory
from architera.workflow.progress import STAGES, RichProgressHandler, stage
from architera.workflow.recovery import RunFailure, RunMetadata, execute, load_run

# Main Typer application.
# Registers CLI commands and controls application-wide behavior.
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


# Register commands for managing the local knowledge base.
app.add_typer(knowledge_app, name="knowledge")


@app.callback()
def main() -> None:
    """Root callback for the ArchItera CLI application."""


def _progress_handler(command: str) -> logging.Handler:
    """Select a progress handler for the current terminal environment."""

    subtitles = {
        "scan": "Repository scan",
        "roadmap": "Strategic modernization",
        "run": "Scoped modernization",
        "resume": "Resume modernization",
    }

    subtitle = subtitles.get(command, "Modernization")

    # Use interactive Rich progress only when the terminal supports it.
    # CI environments and redirected output use plain text logging.
    if (
        sys.stdout.isatty()
        and sys.stderr.isatty()
        and "NO_COLOR" not in os.environ
        and "CI" not in os.environ
        and os.environ.get("TERM") not in {"dumb", "unknown"}
    ):
        console = Console(
            stderr=True,
            markup=False,
            highlight=False,
        )

        if console.is_interactive:
            console.rule(
                Text.assemble(
                    ("ArchItera", "bold cyan"),
                    ("  /  " + subtitle, "dim"),
                ),
                align="left",
                style="dim cyan",
            )

            return RichProgressHandler(console)

    # Fallback for non-interactive terminals and CI environments.
    typer.echo(f"ArchItera | {subtitle}", err=True)

    handler = logging.StreamHandler()

    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))

    return handler


def _with_progress(command):
    """Configure progress logging for a single CLI command."""

    # Preserve function metadata and signature for Typer.
    @wraps(command)
    def wrapped(*args, **kwargs):

        logger = logging.getLogger("architera.workflow.progress")

        # Remember the previous logging configuration.
        level, propagate = logger.level, logger.propagate

        handler = _progress_handler(command.__name__)

        logger.setLevel(logging.DEBUG if kwargs.get("debug") else logging.INFO)

        logger.propagate = False

        logger.addHandler(handler)

        try:
            logger.debug("event=progress_enabled")

            return command(*args, **kwargs)

        finally:
            # Restore logging configuration even when execution fails.
            logger.removeHandler(handler)
            handler.close()

            logger.setLevel(level)
            logger.propagate = propagate

    return wrapped


@app.command()
@_with_progress
def scan(
    source: Annotated[str, typer.Argument(help="Local repository path or remote Git URL.")],
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Snapshot output directory.")
    ] = Path(".architera"),
) -> None:
    """Scan a repository and generate a structured JSON snapshot."""

    typer.echo("Resolving repository...")

    try:
        # Resolve either a local repository or a remote Git URL.
        with resolve_repository(source) as root:
            typer.echo(f"Scanning repository: {root.name}")

            # Perform deterministic static analysis without LLM calls.
            with stage("scan_repository") as metrics:
                snapshot = scan_repository(root)

                metrics["files"] = len(snapshot.files)

        output.mkdir(
            parents=True,
            exist_ok=True,
        )

        snapshot_path = output / f"{snapshot.repository_name}-snapshot.json"

        # Serialize the complete validated repository snapshot.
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
        typer.echo(
            f"Error: {error}",
            err=True,
        )

        raise typer.Exit(code=1) from error

    # Display a deterministic repository scan summary.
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
def roadmap(
    source: Annotated[str, typer.Argument(help="Local repository path or remote Git URL.")],
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Roadmap output directory.")
    ] = Path(".architera"),
    with_knowledge: Annotated[
        bool, typer.Option("--with-knowledge", help="Use cached Android guidance in LLM requests.")
    ] = False,
    allow_structural_summary: Annotated[
        bool,
        typer.Option(
            "--allow-structural-summary",
            help="Send repository-wide counts, path and line hints to the LLM.",
        ),
    ] = False,
    debug: Annotated[bool, typer.Option("--debug", help="Display sanitized diagnostics.")] = False,
) -> None:
    """Generate a global architecture modernization strategy."""

    # Explicitly inform the user about repository data transmission.
    typer.echo("Repository metadata is sent to the configured LLM.")

    typer.echo("Source investigation is disabled.")

    if allow_structural_summary:
        typer.echo("Repository-wide structural summaries will be sent to the configured LLM.")

    with _errors(debug):
        # Validate repository input before accessing it.
        validate_source(source)

        # Initialize the selected LLM provider.
        settings = load_settings()
        llm = create_llm(settings)

        # Validate the configured output location.
        output = check_path(output)

        with resolve_repository(source) as root:
            # Collect deterministic information about the entire repository.
            with stage("scan_repository") as metrics:
                snapshot = scan_repository(root)

                metrics["files"] = len(snapshot.files)

            # Strategic modernization does not require a scoped request,
            # source access authorization or ticket revision budget.
            run_info = RunMetadata.create_strategic(
                source=source,
                root=root,
                snapshot=snapshot,
                settings=settings,
                allow_structural_summary=allow_structural_summary,
            )

            knowledge_context = _prepare_knowledge(with_knowledge, snapshot, run_info.request)
            directory = _create_run_directory(
                output,
                snapshot.repository_name,
                run_info.run_id,
            )

            # Hold exclusive access during execution and report export.
            with locked_directory(directory):
                _execute(
                    directory,
                    root,
                    run_info,
                    snapshot,
                    settings,
                    llm,
                    resume=False,
                    knowledge_context=knowledge_context,
                )


@app.command()
@_with_progress
def run(
    source: Annotated[str, typer.Argument(help="Local repository path or remote Git URL.")],
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Modernization report directory.")
    ] = Path(".architera"),
    focus: Annotated[
        str | None,
        typer.Option(help="Feature, module or architecture area to modernize."),
    ] = None,
    goal: Annotated[
        str | None,
        typer.Option(help="Desired modernization outcome."),
    ] = None,
    max_tickets: Annotated[int, typer.Option(min=1, help="Maximum number of tickets.")] = 5,
    max_revisions: Annotated[
        int, typer.Option(min=0, help="Global budget for ticket revisions.")
    ] = 2,
    with_knowledge: Annotated[
        bool, typer.Option("--with-knowledge", help="Use cached Android guidance in LLM requests.")
    ] = False,
    allow_structural_summary: Annotated[
        bool,
        typer.Option(
            "--allow-structural-summary",
            help="Record consent for resume. Scoped runs do not send structural summaries.",
        ),
    ] = False,
    allow_source_access: Annotated[
        bool,
        typer.Option(
            "--allow-source-access",
            help="Read source files within the scope and send selected snippets to the LLM.",
        ),
    ] = False,
    allow_supporting_changes: Annotated[
        bool,
        typer.Option(
            "--allow-supporting-changes/--no-supporting-changes",
            help="Allow related components in the modernization scope.",
        ),
    ] = True,
    debug: Annotated[bool, typer.Option("--debug", help="Display sanitized diagnostics.")] = False,
) -> None:
    """Run scoped, evidence-grounded modernization."""

    typer.echo("Repository metadata is sent to the configured LLM.")

    # Convert CLI parameters into a validated modernization request.
    request = ModernizationRequest(
        focus=focus,
        goal=goal,
        max_tickets=max_tickets,
        allow_supporting_changes=allow_supporting_changes,
    )

    # Display the requested iteration configuration.
    typer.echo(f"Maximum tickets: {request.max_tickets}")
    typer.echo(f"Maximum revisions: {max_revisions}")
    typer.echo(f"Supporting changes: {allow_supporting_changes}")
    typer.echo(f"Source access: {allow_source_access}")

    # Structural summaries and source access are separate permissions.
    if allow_structural_summary:
        typer.echo("Consent recorded. Scoped runs do not send structural summaries.")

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
            # Perform the initial repository scan.
            with stage("scan_repository") as metrics:
                snapshot = scan_repository(root)

                metrics["files"] = len(snapshot.files)

            # Store the original request, permissions and revision budget
            # so that the scoped workflow can be restored safely.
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

            knowledge_context = _prepare_knowledge(with_knowledge, snapshot, run_info.request)
            directory = _create_run_directory(
                output,
                snapshot.repository_name,
                run_info.run_id,
            )

            with locked_directory(directory):
                _execute(
                    directory,
                    root,
                    run_info,
                    snapshot,
                    settings,
                    llm,
                    resume=False,
                    knowledge_context=knowledge_context,
                )


@app.command()
@_with_progress
def resume(
    run_directory: Path,
    allow_source_access: Annotated[bool, typer.Option("--allow-source-access")] = False,
    allow_structural_summary: Annotated[bool, typer.Option("--allow-structural-summary")] = False,
    debug: Annotated[bool, typer.Option("--debug", help="Display sanitized diagnostics.")] = False,
) -> None:
    """Continue an unfinished strategic or scoped modernization run."""

    with _errors(debug):
        settings = load_settings()

        # Acquire exclusive access to an existing run directory.
        with locked_directory(run_directory) as directory:
            # Restore original metadata, repository snapshot,
            # workflow type and data transmission permissions.
            info, snapshot = load_run(
                directory,
                settings,
                allow_source_access,
                allow_structural_summary,
            )

            llm = create_llm(settings)

            # Restore access to the original repository.
            # Remote repositories are restored at their original revision.
            with resolve_repository(
                info.source,
                revision=info.commit_sha if info.remote else None,
            ) as root:
                # Verify repository identity before reusing saved state.
                info.verify_repository(
                    root,
                    directory,
                )

                # Recovery determines which workflow must be resumed.
                _execute(
                    directory,
                    root,
                    info,
                    snapshot,
                    settings,
                    llm,
                    resume=True,
                )


def _create_run_directory(
    output: Path,
    repository_name: str,
    run_id: str,
) -> Path:
    """Create a private output directory for a modernization run."""

    # Prevent repository names from introducing additional path components.
    if (
        not repository_name
        or Path(repository_name).name != repository_name
        or repository_name in {".", ".."}
    ):
        raise RecoveryError("Invalid repository name.")

    directory = check_path(output / repository_name / run_id)

    # Existing run directories must never be overwritten.
    directory.mkdir(
        parents=True,
        mode=0o700,
        exist_ok=False,
    )

    return directory


@contextmanager
def _errors(debug):
    """Handle CLI errors consistently across modernization commands."""

    try:
        # Execute the corresponding with block.
        yield

    except typer.Exit:
        # Preserve explicitly requested CLI exit codes.
        raise

    except (
        KnowledgeUnavailable,
        LLMConfigurationError,
        RepositoryURLError,
        RecoveryError,
    ) as error:
        typer.echo(
            f"Error: {error}",
            err=True,
        )

    except Exception as error:
        # Avoid displaying raw exceptions that may contain sensitive
        # repository information or provider responses.
        typer.echo(
            "Workflow failed. Check repository access and checkpoint storage.",
            err=True,
        )

        if debug:
            typer.echo(
                f"DEBUG {type(error).__name__}",
                err=True,
            )

    else:
        return

    raise typer.Exit(1) from None


def _prepare_knowledge(enabled, snapshot, request=None):
    """Only new Android runs may consult the local index."""
    if not enabled:
        return None
    if snapshot.android is None:
        typer.echo("Skipping knowledge retrieval. No Android project detected.")
        return None
    context = retrieve_knowledge(request)
    if context:
        typer.echo("Cached Android guidance may be sent to the configured LLM.")
    else:
        typer.echo("No matching guidance fits the knowledge budget.")
    return context


def _execute(
    output_dir,
    root,
    info,
    snapshot,
    settings,
    llm,
    *,
    resume,
    knowledge_context=None,
):
    """Execute or resume modernization and display the appropriate results."""

    typer.echo(f"Run directory: {output_dir}")
    # Select the report exporter using the persistent workflow type.
    # The same selection is applied to new and resumed executions.
    exporter = StrategicReportExporter() if info.is_strategic else ScopedReportExporter()

    try:
        # Delegate graph selection, execution,
        # checkpoint management and report generation.
        state, exported_files = execute(
            output_dir,
            root,
            info,
            snapshot,
            settings,
            llm,
            exporter,
            resume=resume,
            knowledge_context=knowledge_context,
        )

    except RunFailure as error:
        _handle_run_failure(
            error,
            info,
            output_dir,
        )

    finally:
        if info._usage is not None:
            typer.echo(usage_summary(info._usage))

    # Each workflow has a different result structure and summary.
    if info.is_strategic:
        _print_strategic_summary(
            state,
            snapshot,
            exported_files,
            output_dir,
        )

    else:
        _print_scoped_summary(
            state,
            snapshot,
            info.max_revisions,
            exported_files,
            output_dir,
        )


def _handle_run_failure(
    error: RunFailure,
    info: RunMetadata,
    output_dir: Path,
) -> None:
    """Display sanitized workflow failures and available recovery instructions."""

    failure = error.failure

    label = STAGES.get(
        error.stage,
        "Initialization",
    )

    status = f" (HTTP {failure.status})" if failure.status else ""

    typer.echo(
        f"Workflow failed: {failure.category}{status} during {label}.",
        err=True,
    )

    typer.echo(
        "Retries exhausted." if failure.exhausted else "Retries not exhausted.",
        err=True,
    )

    # Provide an actionable recommendation based on the failure category.
    hint = {
        "context_budget": (
            "Mandatory context exceeds the configured byte limit. Check CONTEXT_REPOSITORY_BYTES, "
            "CONTEXT_PLANNING_BYTES and CONTEXT_INPUT_BYTES before resuming."
        ),
        "authentication": ("Check the selected provider's API key and permissions."),
        "model": ("Check model availability and access for your account."),
        "quota": ("Check the provider's quota and billing settings."),
        "invalid_request": ("Check model support for structured output and tool calls."),
        "checkpoint": ("Check private storage, permissions and available space."),
        "rate_limit": ("Wait for the provider's rate limit to reset."),
        "timeout": ("Check connectivity and LLM_TIMEOUT."),
        "network": ("Check connectivity to the configured provider."),
        "unavailable": ("Wait for the provider to become available."),
    }.get(failure.category)

    if hint:
        typer.echo(
            hint,
            err=True,
        )

    # Provide the same resume command for strategic and scoped runs.
    if error.recoverable:
        command = [
            "architera",
            "resume",
            str(output_dir),
        ]

        if info.source_access_enabled:
            command.append("--allow-source-access")

        if info.structural_summary_enabled:
            command.append("--allow-structural-summary")

        # Quote command arguments safely for shell usage.
        typer.echo(
            "Resume saved stages with " + shlex.join(command),
            err=True,
        )

    else:
        typer.echo(
            "No usable checkpoint.",
            err=True,
        )

    typer.echo(
        "Use --debug for sanitized diagnostics.",
        err=True,
    )

    # Exit code 130 represents a user interruption.
    raise typer.Exit(130 if failure.category == "interrupted" else 1) from None


def _print_architecture_summary(state) -> None:
    """Display architecture analysis and global roadmap metrics."""

    analysis = state.get("analysis")

    if analysis is not None:
        typer.echo(f"Architecture areas assessed: {len(analysis.area_assessments)}")

        typer.echo(f"Findings: {len(analysis.findings)}")

    roadmap = state.get("roadmap")

    if roadmap is not None:
        initiative_count = sum(len(phase.initiatives) for phase in roadmap.phases)

        typer.echo(f"Roadmap phases: {len(roadmap.phases)}")

        typer.echo(f"Global initiatives: {initiative_count}")


def _print_strategic_summary(
    state,
    snapshot,
    exported_files,
    output_dir,
) -> None:
    """Display results of strategic modernization."""

    typer.echo("")
    typer.echo("--- Strategic Modernization Summary ---")

    typer.echo(f"Repository: {snapshot.repository_name}")

    # Strategic modernization does not contain ticket processing,
    # revision history or individual ticket evaluations.
    ready = state.get("analysis") is not None and state.get("roadmap") is not None

    status = "ready_for_review" if ready else "human_review_required"

    typer.echo(f"Status: {status}")

    _print_architecture_summary(state)

    _print_exported_reports(
        exported_files,
        output_dir,
    )

    if ready:
        typer.echo("Modernization roadmap is ready for human review.")

        typer.echo("No source code changes have been performed.")

    else:
        typer.echo(
            "Strategic modernization results are incomplete.",
            err=True,
        )

        raise typer.Exit(code=2)


def _print_scoped_summary(
    state,
    snapshot,
    max_revisions,
    exported_files,
    output_dir,
) -> None:
    """Display results of a scoped modernization iteration."""

    typer.echo("")
    typer.echo("--- Modernization Summary ---")

    typer.echo(f"Repository: {snapshot.repository_name}")

    typer.echo(f"Status: {state['status']}")

    typer.echo(f"Revisions: {state['revision_count']}/{max_revisions}")

    reason = state.get("termination_reason")

    if reason:
        typer.echo(f"Reason: {reason}")

    # Reuse the repository-level architecture summary.
    _print_architecture_summary(state)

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

    _print_exported_reports(
        exported_files,
        output_dir,
    )

    # Convert the final workflow status into a human-readable
    # message and an appropriate CLI exit code.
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


def _print_exported_reports(
    exported_files,
    output_dir,
) -> None:
    """Display generated report files and their output directory."""

    typer.echo("")
    typer.echo("--- Exported Reports ---")

    for path in exported_files:
        typer.echo(f"  {path.name}")

    typer.echo("")

    typer.echo(f"Reports directory: {output_dir.resolve()}")


# Allow the CLI to be executed directly as a Python module or script.
if __name__ == "__main__":
    app()
