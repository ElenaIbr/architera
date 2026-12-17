"""Manage persistent execution and recovery of modernization workflows."""

import hashlib
import json
import sqlite3
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, PrivateAttr, TypeAdapter, ValidationError

from architera.codebase.access import RepositoryAccess
from architera.codebase.policy import AccessPolicy
from architera.codebase.tools import CodebaseTools
from architera.export.usage import export_usage
from architera.llm.config import LLMSettings
from architera.llm.factory import PROVIDER_KEYS
from architera.llm.resilience import ProviderFailure, classify
from architera.llm.usage import UsageReport, UsageSession, active_usage
from architera.models.planning.request import ModernizationRequest
from architera.models.snapshot import RepositorySnapshot
from architera.planning.validator import ScopeValidator
from architera.repository.resolver import is_remote_repository, validate_source
from architera.scanners.common.files import scan_files
from architera.scanners.common.git import collect_git_metadata
from architera.workflow.checkpoint import (
    RecoveryError,
    StateJSON,
    atomic_write,
    guard,
    open_saver,
)
from architera.workflow.graph import (
    ScopedModernizationWorkflow,
    StrategicModernizationWorkflow,
    workflow_config,
)
from architera.workflow.progress import stage, stage_listener
from architera.workflow.state import (
    ScopedWorkflowState,
    StrategicWorkflowState,
)

# Workflow compatibility versions.
#
# Scoped workflow version 2 starts directly with scope resolution
# and no longer requires global architecture analysis or roadmap generation.
#
# The strategic graph and checkpoint serialization format are unchanged.
VERSION = "scoped-2/sqlite-json-1"
STRATEGIC_VERSION = "strategic-1/sqlite-json-1"

SUPPORTED_VERSIONS = {
    VERSION,
    STRATEGIC_VERSION,
}


# Nodes belonging to the strategic modernization graph.
STRATEGIC_STAGES = {
    "analyze",
    "generate_roadmap",
}


# Nodes belonging to the independent scoped modernization graph.
SCOPED_STAGES = {
    "resolve_scope",
    "generate_plan",
    "decompose_tickets",
    "select_ticket",
    "investigate_ticket",
    "refine_ticket",
    "evaluate_ticket",
    "schedule_revision",
    "evaluate_batch",
    "finalize",
}


# Scoped stages that may execute without source-access authorization.
SCOPED_STAGES_WITHOUT_SOURCE_ACCESS = {
    "resolve_scope",
    "generate_plan",
    "decompose_tickets",
    "finalize",
}


# Lifecycle stages outside the LangGraph graph.
LIFECYCLE_STAGES = {
    "initialize",
    "export_reports",
}


def now() -> datetime:
    """Return the current UTC timestamp."""
    return datetime.now(UTC)


def fingerprint(files) -> str:
    """Calculate a deterministic fingerprint of the repository inventory."""

    entries = sorted(
        (
            file.path,
            file.content_hash,
            file.size_bytes,
        )
        for file in files
    )

    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def credentials(settings: LLMSettings) -> tuple[bytes, ...]:
    """Collect configured credentials for sensitive-data detection.

    Credential values are used to prevent accidental persistence.
    They must not be written into reports or checkpoint metadata.
    """

    return tuple(
        key.get_secret_value().strip().encode()
        for field in PROVIDER_KEYS.values()
        if ((key := getattr(settings, field)) and key.get_secret_value().strip())
    )


class RunMetadata(BaseModel):
    """Persistent identity and execution metadata for a modernization run.

    Binds a checkpoint to its original repository, snapshot,
    workflow version, model configuration and permissions.
    """

    # Transient CLI summary, excluded from persistent checkpoint identity.
    _usage: UsageReport | None = PrivateAttr(default=None)

    # Repository and workflow identity.

    run_id: str = Field(pattern=r"^[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}$")

    compatibility: str

    source: str
    remote: bool
    commit_sha: str | None

    fingerprint: str
    snapshot_sha256: str
    # Omit for pre-knowledge runs to preserve their exact checkpoint identity.
    knowledge_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)

    # Scoped modernization request.
    # Strategic modernization does not require a scoped request.

    request: ModernizationRequest | None

    # LLM configuration.

    provider: str
    model: str
    temperature: float
    timeout: float
    retries: int

    # Explicit data transmission permissions.

    source_access_enabled: bool
    structural_summary_enabled: bool

    # Revision budget applies only to scoped modernization.

    max_revisions: int | None = Field(ge=0)

    # Execution timestamps.

    created_at: datetime
    updated_at: datetime

    # Persistent execution lifecycle.

    execution_status: Literal[
        "running",
        "failed",
        "interrupted",
        "completed",
        "requires_review",
    ] = "running"

    last_stage: str = "initialize"
    failure_category: str | None = None

    @property
    def is_strategic(self) -> bool:
        """Determine whether the run belongs to strategic modernization."""

        return self.compatibility == STRATEGIC_VERSION

    @classmethod
    def create(
        cls,
        source,
        root,
        snapshot,
        settings,
        request,
        allow_source_access,
        allow_structural_summary,
        max_revisions,
        *,
        compatibility: str = VERSION,
    ):
        """Create metadata for a new modernization run."""

        created = now()

        remote = is_remote_repository(source)

        return cls(
            run_id=f"{created:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}",
            compatibility=compatibility,
            source=source if remote else str(root.resolve()),
            remote=remote,
            commit_sha=snapshot.git.commit_sha if snapshot.git else None,
            fingerprint=fingerprint(snapshot.files),
            snapshot_sha256=hashlib.sha256(snapshot.model_dump_json(indent=2).encode()).hexdigest(),
            request=request,
            provider=settings.llm_provider,
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout,
            retries=settings.llm_max_retries,
            source_access_enabled=allow_source_access,
            structural_summary_enabled=allow_structural_summary,
            max_revisions=max_revisions,
            created_at=created,
            updated_at=created,
        )

    @classmethod
    def create_strategic(
        cls,
        source,
        root,
        snapshot,
        settings,
        allow_structural_summary: bool,
    ):
        """Create persistent metadata for strategic modernization."""

        # Reuse the common run initialization logic.
        # Strategic modernization does not use scoped requests,
        # source investigation or ticket revision budgets.
        return cls.create(
            source=source,
            root=root,
            snapshot=snapshot,
            settings=settings,
            request=None,
            allow_source_access=False,
            allow_structural_summary=allow_structural_summary,
            max_revisions=None,
            compatibility=STRATEGIC_VERSION,
        )

    def identity(self) -> bytes:
        """Serialize the immutable identity of the current run."""

        # Execution progress may change while the identity must remain
        # stable throughout the lifetime of the checkpoint.
        return self.model_dump_json(
            exclude={
                "updated_at",
                "execution_status",
                "last_stage",
                "failure_category",
            }
        ).encode()

    def save(
        self,
        directory: Path,
        keys: tuple[bytes, ...],
    ) -> None:
        """Persist current execution metadata."""

        self.updated_at = now()

        data = self.model_dump(mode="json")

        data["status"] = self.execution_status

        atomic_write(
            directory / "run.json",
            guard(
                json.dumps(data, indent=2).encode(),
                keys,
            ),
        )

    def verify_repository(
        self,
        root: Path,
        directory: Path,
    ) -> None:
        """Verify that the repository still matches the original run."""

        git = collect_git_metadata(root)

        # Verify the original Git revision.
        if (git.commit_sha if git else None) != self.commit_sha:
            raise RecoveryError("Repository revision changed.")

        warnings = []

        # Rebuild the file inventory while excluding the current
        # run directory and its generated artifacts.
        files = scan_files(
            root,
            warnings,
            exclude_directory=directory,
        )

        # Refuse to resume when repository contents have changed
        # or when the inventory could not be verified reliably.
        if warnings or fingerprint(files) != self.fingerprint:
            raise RecoveryError("Repository contents changed or could not be verified.")


def _run_config(run: RunMetadata) -> dict:
    """Build LangGraph configuration for the selected workflow."""

    if run.is_strategic:
        # A strategic run must not contain scoped planning parameters
        # or authorization for source investigation.
        if run.request is not None or run.max_revisions is not None or run.source_access_enabled:
            raise RecoveryError("Invalid strategic workflow configuration.")

        # The strategic graph is linear and does not contain
        # ticket processing or revision loops.
        return {
            "configurable": {
                "thread_id": run.run_id,
            },
        }

    # Scoped modernization requires both a valid request
    # and a configured revision budget.
    if run.compatibility != VERSION or run.request is None or run.max_revisions is None:
        raise RecoveryError("Invalid scoped workflow configuration.")

    return workflow_config(
        run.request,
        run.max_revisions,
        run.run_id,
    )


def load_run(
    directory: Path,
    settings: LLMSettings,
    source_access: bool,
    summary: bool,
):
    """Load and validate a previously saved modernization run."""

    try:
        # Restore the original persisted run metadata.
        run = RunMetadata.model_validate_json(
            (directory / "run.json").read_bytes(),
            strict=True,
        )

        # Completed executions must not be resumed.
        if run.execution_status in {
            "completed",
            "requires_review",
        }:
            raise RecoveryError("This run has already finished. Review its reports.")

        # Checkpoints must match a supported workflow topology.
        # Older scoped graphs cannot be restored into the independent
        # scoped modernization workflow.
        if run.compatibility not in SUPPORTED_VERSIONS:
            raise RecoveryError(
                "Incompatible workflow version. "
                "Use the original ArchItera version or start a new run."
            )

        if run.run_id != directory.name:
            raise RecoveryError("Incompatible workflow or run identity.")

        # Validate the saved stage against the selected workflow.
        workflow_stages = STRATEGIC_STAGES if run.is_strategic else SCOPED_STAGES

        allowed_stages = workflow_stages | LIFECYCLE_STAGES

        if run.last_stage not in allowed_stages:
            raise RecoveryError("Incompatible workflow or run identity.")

        # Validate workflow-specific configuration before recovery.
        config = _run_config(run)

        # The model identity and temperature must match the original run.
        # Timeout and retry settings may be adjusted between attempts.
        if (
            run.provider,
            run.model,
            run.temperature,
        ) != (
            settings.llm_provider,
            settings.llm_model,
            settings.llm_temperature,
        ):
            raise RecoveryError("Restore the original LLM_PROVIDER, LLM_MODEL and LLM_TEMPERATURE.")

        # The original data transmission permissions
        # must be explicitly repeated when resuming.
        if (
            source_access,
            summary,
        ) != (
            run.source_access_enabled,
            run.structural_summary_enabled,
        ):
            raise RecoveryError(
                "Repeat the original permissions for --allow-source-access "
                "and --allow-structural-summary."
            )

        validate_source(run.source)

        # Validate the original repository type and revision.
        if run.remote != is_remote_repository(run.source) or (run.remote and not run.commit_sha):
            raise RecoveryError("Cannot verify the original repository identity.")

        # Local repositories must still exist at their original path.
        if not run.remote:
            path = Path(run.source)

            if not path.is_absolute() or not path.is_dir() or path.resolve() != path:
                raise RecoveryError("The original local repository is unavailable.")

        # Restore and verify the saved deterministic repository snapshot.
        raw = (directory / "snapshot.json").read_bytes()

        if hashlib.sha256(raw).hexdigest() != run.snapshot_sha256:
            raise RecoveryError("Saved snapshot does not match the run.")

        snapshot = RepositorySnapshot.model_validate_json(raw)

        if fingerprint(snapshot.files) != run.fingerprint:
            raise RecoveryError("Invalid snapshot inventory.")

        # Verify the checkpoint binding before contacting a remote
        # Git server using a stored repository URL.
        if run.remote:
            serde = StateJSON(
                directory,
                snapshot,
                run.identity(),
                credentials(settings),
            )

            with open_saver(
                directory,
                serde,
                resume=True,
            ) as saver:
                if saver.get_tuple(config) is None:
                    raise RecoveryError("Missing checkpoint for this repository.")

        return run, snapshot

    except (OSError, ValidationError) as error:
        raise RecoveryError("Missing or invalid run metadata or snapshot.") from error


def _knowledge_digest(context: str | None) -> str | None:
    return hashlib.sha256(context.encode()).hexdigest() if context is not None else None


def validate_strategic_state(
    saved,
    run: RunMetadata,
    snapshot: RepositorySnapshot,
):
    """Validate restored strategic workflow state."""

    state = TypeAdapter(StrategicWorkflowState).validate_python(
        saved.values,
        strict=True,
    )

    # Verify repository identity, original permission and
    # the next scheduled stage of the strategic graph.
    if (
        state["snapshot"] != snapshot
        or _knowledge_digest(state.get("knowledge_context")) != run.knowledge_sha256
        or state["allow_structural_summary"] != run.structural_summary_enabled
        or len(saved.next) > 1
        or set(saved.next) - STRATEGIC_STAGES
    ):
        raise RecoveryError("Strategic checkpoint state does not match this run.")

    analysis = state.get("analysis")

    roadmap = state.get("roadmap")

    # The strategic graph is linear.
    # A pending stage cannot already have a result.
    if ("analyze" in saved.next and analysis is not None) or (
        "generate_roadmap" in saved.next and roadmap is not None
    ):
        raise RecoveryError("Strategic checkpoint schedules a completed stage.")

    # Roadmap generation requires a completed architecture analysis.
    if "generate_roadmap" in saved.next and analysis is None:
        raise RecoveryError("Strategic checkpoint is missing architecture analysis.")

    # A roadmap must not exist without its architecture analysis.
    if roadmap is not None and analysis is None:
        raise RecoveryError("Strategic checkpoint contains an invalid roadmap.")

    # A completed graph must contain both strategic results.
    if not saved.next and (analysis is None or roadmap is None):
        raise RecoveryError("Completed strategic checkpoint is incomplete.")

    return state


def validate_scoped_state(
    saved,
    run: RunMetadata,
    snapshot: RepositorySnapshot,
    root: Path,
):
    """Validate restored independent scoped workflow state.

    Strategic artifacts are optional and are not required
    to restore scoped planning or ticket processing.
    """

    if run.request is None or run.max_revisions is None:
        raise RecoveryError("Missing scoped modernization configuration.")

    state = TypeAdapter(ScopedWorkflowState).validate_python(
        saved.values,
        strict=True,
    )

    # Verify repository identity, user request, permissions,
    # revision history and the current position in the scoped graph.
    if (
        state["snapshot"] != snapshot
        or _knowledge_digest(state.get("knowledge_context")) != run.knowledge_sha256
        or state["repository_root"] != root
        or state["request"] != run.request
        or state["allow_source_access"] != run.source_access_enabled
        or state["allow_structural_summary"] != run.structural_summary_enabled
        or state["max_revisions"] != run.max_revisions
        or not 0 <= state["revision_count"] <= run.max_revisions
        or state["revision_count"] != len(state["revision_history"])
        or len(saved.next) > 1
        or set(saved.next) - SCOPED_STAGES
        or (not saved.next and state["status"] == "running")
    ):
        raise RecoveryError("Checkpoint state does not match this run.")

    scope = state.get("scope")

    # Validate that the restored modernization scope is still
    # compatible with the original snapshot and request.
    if scope and ScopeValidator().validate(
        snapshot,
        run.request,
        scope,
    ):
        raise RecoveryError("Checkpoint contains an invalid scope.")

    # A workflow without source access may only contain
    # scope resolution, planning and draft generation results.
    if not run.source_access_enabled and (
        state["investigations"]
        or state["refined_tickets"]
        or state["individual_evaluations"]
        or set(saved.next) - SCOPED_STAGES_WITHOUT_SOURCE_ACCESS
    ):
        raise RecoveryError("Checkpoint requires unauthorized source access.")

    # Verify restored evidence against the current repository.
    if state["investigations"]:
        if not scope:
            raise RecoveryError("Missing investigation scope.")

        policy = AccessPolicy(
            allow_source_access=True,
            allowed_components=scope.investigation_paths(run.request.allow_supporting_changes),
        )

        tools = CodebaseTools(
            RepositoryAccess(
                root,
                snapshot,
                policy,
            )
        )

        for item in state["investigations"].values():
            for evidence in item.evidence:
                observed = tools.read_file(
                    evidence.path,
                    evidence.start_line,
                    evidence.end_line,
                )

                if observed.content != evidence.content or observed.end_line != evidence.end_line:
                    raise RecoveryError("Saved evidence does not match the repository.")

    return state


def validate_state(
    saved,
    run: RunMetadata,
    snapshot: RepositorySnapshot,
    root: Path,
):
    """Select checkpoint validation according to the workflow type."""

    if run.is_strategic:
        return validate_strategic_state(
            saved,
            run,
            snapshot,
        )

    if run.compatibility != VERSION:
        raise RecoveryError("Unsupported workflow version.")

    return validate_scoped_state(
        saved,
        run,
        snapshot,
        root,
    )


class RunFailure(RuntimeError):
    """Represent a normalized execution failure and recovery availability."""

    def __init__(
        self,
        failure: ProviderFailure,
        stage_name: str,
        recoverable: bool,
    ):
        self.failure = failure

        self.stage = stage_name

        self.recoverable = recoverable

        super().__init__(failure.category)


def execute(
    directory,
    root,
    run,
    snapshot,
    settings,
    llm,
    exporter,
    *,
    resume=False,
    knowledge_context: str | None = None,
):
    """Execute modernization and record initialization failures."""

    keys = credentials(settings)
    if not resume:
        run.knowledge_sha256 = _knowledge_digest(knowledge_context)

    try:
        return _execute_graph(
            directory,
            root,
            run,
            snapshot,
            keys,
            llm,
            exporter,
            settings=settings,
            resume=resume,
            knowledge_context=knowledge_context,
        )

    except RunFailure:
        raise

    except Exception as error:
        # A failed resume must not replace the original recovery point.
        if resume:
            raise RecoveryError("Cannot open or validate the saved checkpoint.") from error

        run.execution_status = "failed"

        run.failure_category = (
            "checkpoint"
            if isinstance(
                error,
                (OSError, sqlite3.Error, RecoveryError),
            )
            else classify(error).category
        )

        run.save(
            directory,
            keys,
        )

        raise RunFailure(
            ProviderFailure(run.failure_category),
            "initialize",
            False,
        ) from error


def _execute_graph(
    directory,
    root,
    run,
    snapshot,
    keys,
    llm,
    exporter,
    *,
    resume,
    settings,
    knowledge_context,
):
    """Execute or resume the selected modernization graph."""

    config = _run_config(run)

    # The same checkpoint serializer and SQLite infrastructure
    # are used by both modernization workflows.
    serde = StateJSON(
        root,
        snapshot,
        run.identity(),
        keys,
    )

    # Initialize persistent run artifacts only for a new execution.
    # Existing artifacts must not be overwritten during resume.
    if not resume:
        run.save(
            directory,
            keys,
        )

        atomic_write(
            directory / "snapshot.json",
            guard(
                snapshot.model_dump_json(indent=2).encode(),
                keys,
            ),
        )

    def mark(name: str):
        """Persist progress whenever a workflow stage starts."""

        run.last_stage = name

        run.save(
            directory,
            keys,
        )

    with open_saver(
        directory,
        serde,
        resume=resume,
    ) as saver:
        # Select the appropriate graph using persistent workflow metadata.
        if run.is_strategic:
            workflow = StrategicModernizationWorkflow(
                llm=llm,
                checkpointer=saver,
            )

        else:
            workflow = ScopedModernizationWorkflow(
                llm=llm,
                checkpointer=saver,
            )

        # Validate restored state before continuing the graph.
        if resume:
            try:
                saved = workflow.graph.get_state(config)

                state = validate_state(
                    saved,
                    run,
                    snapshot,
                    root,
                )

            except Exception as error:
                raise RecoveryError(
                    "Missing, damaged or incompatible workflow checkpoint."
                ) from error

        run._usage = saver.load_usage()
        if run._usage is None:
            run._usage = UsageReport.start(settings, resume=resume)
            saver.save_usage(run._usage)
        execute_stages = not resume or bool(saved.next)
        session = UsageSession(run._usage, saver.save_usage)
        run.execution_status = "running"
        run.failure_category = None

        run.save(
            directory,
            keys,
        )

        # Register a progress listener for the current execution.
        token = stage_listener.set(mark)
        usage_token = active_usage.set(session)

        try:
            if not resume:
                # Initialize the selected workflow with its own
                # required input data and permissions.
                if run.is_strategic:
                    state = workflow.run(
                        snapshot=snapshot,
                        allow_structural_summary=(run.structural_summary_enabled),
                        thread_id=run.run_id,
                        knowledge_context=knowledge_context,
                    )

                else:
                    # Scoped execution starts directly with scope resolution.
                    state = workflow.run(
                        snapshot=snapshot,
                        repository_root=root,
                        request=run.request,
                        max_revisions=run.max_revisions,
                        allow_source_access=(run.source_access_enabled),
                        allow_structural_summary=(run.structural_summary_enabled),
                        thread_id=run.run_id,
                        knowledge_context=knowledge_context,
                    )

            elif saved.next:
                # Continue from the existing checkpoint.
                # None tells LangGraph not to replace the saved input.
                state = workflow.graph.invoke(
                    None,
                    config,
                    durability="sync",
                )

            if execute_stages:
                session.finish()
            # If the graph has already completed but report export failed,
            # resume skips model execution and proceeds directly to export.
            with stage("export_reports") as metrics:
                if run.is_strategic:
                    # Strategic modernization has no ticket lifecycle status.
                    # Successful completion requires both analysis and roadmap.
                    if state.get("analysis") is None or state.get("roadmap") is None:
                        raise RecoveryError("Strategic modernization results are incomplete.")

                    run.execution_status = "completed"

                else:
                    # Scoped completion depends only on the scoped result,
                    # not on the presence of global strategic artifacts.
                    run.execution_status = (
                        "completed"
                        if state["status"]
                        in {
                            "ready_for_review",
                            "no_actionable_changes",
                        }
                        else "requires_review"
                    )

                run.updated_at = now()

                # Exporter selection is handled by the calling CLI command.
                # Completion metadata is published after all report artifacts.
                paths = exporter.export(
                    state=state,
                    output_dir=directory,
                    recovery=run.model_dump(mode="json"),
                    usage=run._usage,
                    keys=keys,
                )

                metrics["reports"] = len(paths)

            return state, paths

        except (Exception, KeyboardInterrupt) as error:
            interrupted = isinstance(
                error,
                KeyboardInterrupt,
            )

            # Normalize provider and application failures.
            failure = ProviderFailure("interrupted") if interrupted else classify(error)

            if isinstance(
                error,
                (sqlite3.Error, RecoveryError),
            ):
                failure = ProviderFailure("checkpoint")

            run.execution_status = "interrupted" if interrupted else "failed"

            run.failure_category = failure.category

            run.save(
                directory,
                keys,
            )

            # A secondary reporting failure must not mask the original failure.
            if execute_stages:
                with suppress(OSError, sqlite3.Error, RecoveryError):
                    session.finish()
            with suppress(OSError, RecoveryError):
                export_usage(run._usage, directory, keys)

            # Determine whether the interrupted or failed execution
            # has a usable checkpoint that can be resumed safely.
            try:
                validate_state(
                    workflow.graph.get_state(config),
                    run,
                    snapshot,
                    root,
                )

                recoverable = not run.remote or bool(run.commit_sha)

            except Exception:
                recoverable = False

            raise RunFailure(
                failure,
                run.last_stage,
                recoverable,
            ) from error

        finally:
            # Always remove the progress listener after execution.
            active_usage.reset(usage_token)
            stage_listener.reset(token)
