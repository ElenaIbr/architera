"""Validate run identity and restore the original inputs before LangGraph resumes."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from architera.codebase.access import RepositoryAccess
from architera.codebase.policy import AccessPolicy
from architera.codebase.tools import CodebaseTools
from architera.llm.config import LLMSettings
from architera.llm.factory import PROVIDER_KEYS
from architera.llm.resilience import ProviderFailure, classify
from architera.models.planning.request import ModernizationRequest
from architera.models.snapshot import RepositorySnapshot
from architera.planning.validator import ScopeValidator
from architera.repository.resolver import is_remote_repository, validate_source
from architera.scanners.common.files import scan_files
from architera.scanners.common.git import collect_git_metadata
from architera.workflow.checkpoint import RecoveryError, StateJSON, atomic_write, guard, open_saver
from architera.workflow.graph import ScopedModernizationWorkflow, workflow_config
from architera.workflow.progress import STAGES, stage, stage_listener
from architera.workflow.state import ScopedWorkflowState

VERSION = "scoped-1/sqlite-json-1"


def now() -> datetime:
    return datetime.now(UTC)


def fingerprint(files) -> str:
    entries = sorted((f.path, f.content_hash, f.size_bytes) for f in files)
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def credentials(settings: LLMSettings) -> tuple[bytes, ...]:
    return tuple(
        key.get_secret_value().strip().encode()
        for field in PROVIDER_KEYS.values()
        if (key := getattr(settings, field)) and key.get_secret_value().strip()
    )


class RunMetadata(BaseModel):
    """The immutable inputs bind the database to one request and one snapshot."""

    run_id: str = Field(pattern=r"^[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}$")
    compatibility: str
    source: str
    remote: bool
    commit_sha: str | None
    fingerprint: str
    snapshot_sha256: str
    request: ModernizationRequest
    provider: str
    model: str
    temperature: float
    timeout: float
    retries: int
    source_access_enabled: bool
    structural_summary_enabled: bool
    max_revisions: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime
    execution_status: Literal[
        "running", "failed", "interrupted", "completed", "requires_review"
    ] = "running"
    last_stage: str = "initialize"
    failure_category: str | None = None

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
    ):
        created = now()
        remote = is_remote_repository(source)
        return cls(
            run_id=f"{created:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}",
            compatibility=VERSION,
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

    def identity(self) -> bytes:
        return self.model_dump_json(
            exclude={"updated_at", "execution_status", "last_stage", "failure_category"}
        ).encode()

    def save(self, directory: Path, keys: tuple[bytes, ...]) -> None:
        self.updated_at = now()
        data = self.model_dump(mode="json")
        data["status"] = self.execution_status
        atomic_write(directory / "run.json", guard(json.dumps(data, indent=2).encode(), keys))

    def verify_repository(self, root: Path, directory: Path) -> None:
        git = collect_git_metadata(root)
        if (git.commit_sha if git else None) != self.commit_sha:
            raise RecoveryError("Repository revision changed.")
        warnings = []
        files = scan_files(root, warnings, exclude_directory=directory)
        if warnings or fingerprint(files) != self.fingerprint:
            raise RecoveryError("Repository contents changed or could not be verified.")


def load_run(directory: Path, settings: LLMSettings, source_access: bool, summary: bool):
    try:
        run = RunMetadata.model_validate_json((directory / "run.json").read_bytes(), strict=True)
        if run.execution_status in {"completed", "requires_review"}:
            raise RecoveryError("This run has already finished. Review its reports.")
        if (
            run.compatibility != VERSION
            or run.run_id != directory.name
            or run.last_stage not in {*STAGES, "initialize"}
        ):
            raise RecoveryError("Incompatible workflow or run identity.")
        if (run.provider, run.model, run.temperature) != (
            settings.llm_provider,
            settings.llm_model,
            settings.llm_temperature,
        ):
            raise RecoveryError("Restore the original LLM_PROVIDER, LLM_MODEL and LLM_TEMPERATURE.")
        if (source_access, summary) != (run.source_access_enabled, run.structural_summary_enabled):
            raise RecoveryError(
                "Repeat the original permissions for --allow-source-access "
                "and --allow-structural-summary."
            )
        validate_source(run.source)
        if run.remote != is_remote_repository(run.source) or (run.remote and not run.commit_sha):
            raise RecoveryError("Cannot verify the original repository identity.")
        if not run.remote:
            path = Path(run.source)
            if not path.is_absolute() or not path.is_dir() or path.resolve() != path:
                raise RecoveryError("The original local repository is unavailable.")
        raw = (directory / "snapshot.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != run.snapshot_sha256:
            raise RecoveryError("Saved snapshot does not match the run.")
        snapshot = RepositorySnapshot.model_validate_json(raw)
        if fingerprint(snapshot.files) != run.fingerprint:
            raise RecoveryError("Invalid snapshot inventory.")
        # Check the binding before using a stored URL to contact a Git server.
        if run.remote:
            serde = StateJSON(directory, snapshot, run.identity(), credentials(settings))
            config = workflow_config(run.request, run.max_revisions, run.run_id)
            with open_saver(directory, serde, resume=True) as saver:
                if saver.get_tuple(config) is None:
                    raise RecoveryError("Missing checkpoint for this repository.")
        return run, snapshot
    except (OSError, ValidationError) as error:
        raise RecoveryError("Missing or invalid run metadata or snapshot.") from error


def validate_state(saved, run: RunMetadata, snapshot: RepositorySnapshot, root: Path):
    """Fail closed before any restored evidence or tool permission can be used."""
    state = TypeAdapter(ScopedWorkflowState).validate_python(saved.values, strict=True)
    if (
        state["snapshot"] != snapshot
        or state["repository_root"] != root
        or state["request"] != run.request
        or state["allow_source_access"] != run.source_access_enabled
        or state["allow_structural_summary"] != run.structural_summary_enabled
        or state["max_revisions"] != run.max_revisions
        or not 0 <= state["revision_count"] <= run.max_revisions
        or state["revision_count"] != len(state["revision_history"])
        or len(saved.next) > 1
        or any(name not in STAGES for name in saved.next)
        or (not saved.next and state["status"] == "running")
    ):
        raise RecoveryError("Checkpoint state does not match this run.")
    scope = state.get("scope")
    if scope and ScopeValidator().validate(snapshot, run.request, scope):
        raise RecoveryError("Checkpoint contains an invalid scope.")
    if not run.source_access_enabled and (
        state["investigations"]
        or state["refined_tickets"]
        or state["individual_evaluations"]
        or set(saved.next)
        - {
            "analyze",
            "generate_roadmap",
            "resolve_scope",
            "generate_plan",
            "decompose_tickets",
            "finalize",
        }
    ):
        raise RecoveryError("Checkpoint requires unauthorized source access.")
    if state["investigations"]:
        if not scope:
            raise RecoveryError("Missing investigation scope.")
        policy = AccessPolicy(
            allow_source_access=True,
            allowed_components=scope.investigation_paths(run.request.allow_supporting_changes),
        )
        tools = CodebaseTools(RepositoryAccess(root, snapshot, policy))
        for item in state["investigations"].values():
            for evidence in item.evidence:
                observed = tools.read_file(evidence.path, evidence.start_line, evidence.end_line)
                if observed.content != evidence.content or observed.end_line != evidence.end_line:
                    raise RecoveryError("Saved evidence does not match the repository.")
    return state


class RunFailure(RuntimeError):
    def __init__(self, failure: ProviderFailure, stage_name: str, recoverable: bool):
        self.failure = failure
        self.stage = stage_name
        self.recoverable = recoverable
        super().__init__(failure.category)


def execute(directory, root, run, snapshot, settings, llm, exporter, *, resume=False):
    """Record initialization failures without replacing an existing resume point."""
    keys = credentials(settings)
    try:
        return _execute_graph(directory, root, run, snapshot, keys, llm, exporter, resume=resume)
    except RunFailure:
        raise
    except Exception as error:
        if resume:
            raise RecoveryError("Cannot open or validate the saved checkpoint.") from error
        run.execution_status = "failed"
        run.failure_category = (
            "checkpoint"
            if isinstance(error, (OSError, sqlite3.Error, RecoveryError))
            else classify(error).category
        )
        run.save(directory, keys)
        raise RunFailure(ProviderFailure(run.failure_category), "initialize", False) from error


def _execute_graph(directory, root, run, snapshot, keys, llm, exporter, *, resume):
    """Execute or resume under the caller's directory lock. Commit reports last."""
    config = workflow_config(run.request, run.max_revisions, run.run_id)
    serde = StateJSON(root, snapshot, run.identity(), keys)
    if not resume:
        run.save(directory, keys)
        atomic_write(
            directory / "snapshot.json", guard(snapshot.model_dump_json(indent=2).encode(), keys)
        )

    def mark(name: str):
        run.last_stage = name
        run.save(directory, keys)

    with open_saver(directory, serde, resume=resume) as saver:
        workflow = ScopedModernizationWorkflow(llm=llm, checkpointer=saver)
        if resume:
            try:
                saved = workflow.graph.get_state(config)
                state = validate_state(saved, run, snapshot, root)
            except Exception as error:
                raise RecoveryError(
                    "Missing, damaged or incompatible workflow checkpoint."
                ) from error
        run.execution_status = "running"
        run.failure_category = None
        run.save(directory, keys)
        token = stage_listener.set(mark)
        try:
            if not resume:
                state = workflow.run(
                    snapshot=snapshot,
                    repository_root=root,
                    request=run.request,
                    max_revisions=run.max_revisions,
                    allow_source_access=run.source_access_enabled,
                    allow_structural_summary=run.structural_summary_enabled,
                    thread_id=run.run_id,
                )
            elif saved.next:
                state = workflow.graph.invoke(None, config, durability="sync")
            with stage("export_reports") as metrics:
                run.execution_status = (
                    "completed"
                    if state["status"] in {"ready_for_review", "no_actionable_changes"}
                    else "requires_review"
                )
                run.updated_at = now()
                paths = exporter.export(
                    state=state,
                    output_dir=directory,
                    recovery=run.model_dump(mode="json"),
                    keys=keys,
                )
                metrics["reports"] = len(paths)
            return state, paths
        except (Exception, KeyboardInterrupt) as error:
            interrupted = isinstance(error, KeyboardInterrupt)
            failure = ProviderFailure("interrupted") if interrupted else classify(error)
            if isinstance(error, (sqlite3.Error, RecoveryError)):
                failure = ProviderFailure("checkpoint")
            run.execution_status = "interrupted" if interrupted else "failed"
            run.failure_category = failure.category
            run.save(directory, keys)
            try:
                validate_state(workflow.graph.get_state(config), run, snapshot, root)
                recoverable = not run.remote or bool(run.commit_sha)
            except Exception:
                recoverable = False
            raise RunFailure(failure, run.last_stage, recoverable) from error
        finally:
            stage_listener.reset(token)
