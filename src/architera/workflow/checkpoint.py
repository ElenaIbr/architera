"""Private, per-run SQLite storage using LangGraph's synchronous saver."""

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.serde.types import ERROR
from langgraph.checkpoint.sqlite import SqliteSaver

from architera.llm.usage import UsageReport
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.scoped import (
    BatchEvaluationResult,
    EvaluationIssue,
    IndividualEvaluationResult,
)
from architera.models.investigation.result import InvestigationResult
from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.draft_batch import DraftTicketBatch
from architera.models.ticket.refined import RefinedTicket
from architera.models.ticket.refined_batch import RefinedTicketBatch

DATABASE = "checkpoint.sqlite"
MODELS = {
    cls.__name__: cls
    for cls in (
        ModernizationRequest,
        ArchitectureAnalysis,
        ModernizationRoadmap,
        ResolvedScope,
        ScopedModernizationPlan,
        DraftTicketBatch,
        InvestigationResult,
        RefinedTicket,
        RefinedTicketBatch,
        EvaluationIssue,
        IndividualEvaluationResult,
        BatchEvaluationResult,
        HumanMessage,
        AIMessage,
        SystemMessage,
        ToolMessage,
    )
}


class RecoveryError(RuntimeError):
    """Fixed diagnostic safe for CLI display."""


def check_path(path: Path) -> Path:
    """Reject symlinks in existing output components, including dangling links."""
    absolute = path.expanduser().absolute()
    if ".." in absolute.parts or any(p.is_symlink() for p in (absolute, *absolute.parents)):
        raise RecoveryError("Use a direct run path without symbolic links or '..'.")
    return absolute


@contextmanager
def locked_directory(path: Path):
    """Hold an advisory lock for the entire run, including restore and export."""
    try:
        import fcntl
    except ImportError:
        raise RecoveryError("Local checkpoints require POSIX file locking.") from None
    path = check_path(path)
    if not path.is_dir():
        raise RecoveryError("Run directory does not exist.")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RecoveryError("This run is already in use.") from None
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RecoveryError("Run directory must be private and owned by the current user.")
        for item in path.iterdir():
            info = item.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
            ):
                raise RecoveryError("Run contains unsafe files or permissions.")
        yield path
    finally:
        os.close(fd)


def atomic_write(path: Path, data: bytes) -> None:
    """Publish a complete owner-only artifact without following its destination."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
    os.replace(temp.name, path)


def guard(data: bytes, keys: tuple[bytes, ...]) -> bytes:
    if any(key and key in data for key in keys) or re.search(
        rb'(?i)\b(?:authorization|x-api-key|x-goog-api-key)\\?["\x27]?\s*:\s*\\?["\x27]?(?:bearer\s+|basic\s+)?[\w./+=-]{6,}',
        data,
    ):
        raise RecoveryError("Sensitive credentials detected. Refusing to persist this data.")
    return data


class StateJSON:
    """Closed JSON codec for LangGraph. No imports, pickle or constructor dispatch from disk."""

    def __init__(
        self,
        root: Path,
        snapshot: RepositorySnapshot,
        identity: bytes,
        keys: tuple[bytes, ...] = (),
    ):
        self.root = root
        self.snapshot = snapshot
        self.identity = identity
        self.keys = keys

    def _encode(self, value: Any) -> dict:
        if isinstance(value, Path):
            return {"$architera": "root"}
        if isinstance(value, RepositorySnapshot):
            # Immutable snapshot.json is verified before opening the graph.
            return {"$architera": "snapshot"}
        name = type(value).__name__
        if MODELS.get(name) is type(value):
            return {"$architera": name, "value": value.model_dump(mode="json")}
        raise RecoveryError("Unsupported checkpoint value.")

    def _decode(self, value: dict) -> Any:
        if "$architera" not in value:
            return value
        kind = value["$architera"]
        if kind == "root":
            return self.root
        if kind == "snapshot":
            return self.snapshot
        if kind not in MODELS:
            raise RecoveryError("Unsupported checkpoint model.")
        return MODELS[kind].model_validate(value["value"])

    def dumps_typed(self, obj: Any) -> tuple[str, bytes]:
        raw = guard(
            json.dumps(
                obj,
                default=self._encode,
                allow_nan=False,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode(),
            self.keys,
        )
        return "architera-json-v1", hashlib.sha256(self.identity + raw).digest() + raw

    def loads_typed(self, data: tuple[str, bytes]) -> Any:
        kind, encoded = data
        raw = encoded[32:]
        if (
            kind != "architera-json-v1"
            or hashlib.sha256(self.identity + raw).digest() != encoded[:32]
        ):
            raise RecoveryError("Incompatible or damaged checkpoint.")
        return json.loads(guard(raw, self.keys), object_hook=self._decode)


class RunSaver(SqliteSaver):
    """Never save LangGraph's raw exception repr as a pending write."""

    def load_usage(self) -> UsageReport | None:
        # Keep counters independent of replayed graph state, including failed attempts.
        with self.cursor() as cursor:
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS llm_usage "
                "(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload BLOB NOT NULL)"
            )
            row = cursor.execute("SELECT kind, payload FROM llm_usage WHERE id=1").fetchone()
        if row is None:
            return None
        return UsageReport.model_validate(self.serde.loads_typed(row), strict=True)

    def save_usage(self, report: UsageReport) -> None:
        data = self.serde.dumps_typed(report.model_dump(mode="json", exclude_computed_fields=True))
        with self.cursor() as cursor:
            cursor.execute("INSERT OR REPLACE INTO llm_usage VALUES (1, ?, ?)", data)

    def put_writes(self, config, writes, task_id, task_path=""):
        safe = [(channel, value) for channel, value in writes if channel != ERROR]
        if safe:
            super().put_writes(config, safe, task_id, task_path)


@contextmanager
def open_saver(directory: Path, serde: StateJSON, *, resume: bool):
    path = directory / DATABASE
    if not resume:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
    elif not path.is_file():
        raise RecoveryError("Checkpoint database is missing.")
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, check_same_thread=False, timeout=0)
    ) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        if resume:
            if connection.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise RecoveryError("Checkpoint database is damaged.")
            if connection.execute("SELECT count(*) FROM checkpoints").fetchone()[0] == 0:
                raise RecoveryError("No saved workflow stage exists.")
        saver = RunSaver(connection, serde=serde)
        saver.setup()
        yield saver
