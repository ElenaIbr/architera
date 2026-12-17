"""Synchronize external knowledge sources into a local document cache."""

import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from architera.knowledge.config import (
    KnowledgeSettings,
    load_knowledge_sources,
)
from architera.knowledge.loader import KnowledgeDocumentLoader
from architera.knowledge.models import (
    KnowledgeDocument,
    KnowledgeSource,
    KnowledgeSources,
)

DOCUMENTS_FILE = "documents.json"

GIT_TIMEOUT = 120

COMMIT_PATTERN = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")


class KnowledgeSyncError(RuntimeError):
    """External knowledge synchronization failed."""


class KnowledgeSynchronizer:
    """Download and cache configured external knowledge documents."""

    def __init__(
        self,
        settings: KnowledgeSettings | None = None,
        loader: KnowledgeDocumentLoader | None = None,
    ) -> None:
        self.settings = settings if settings is not None else KnowledgeSettings()

        self.loader = loader if loader is not None else KnowledgeDocumentLoader()

    def sync(
        self,
        catalog: KnowledgeSources | None = None,
    ) -> list[KnowledgeDocument]:
        """Synchronize enabled knowledge sources and publish the document cache."""

        catalog = catalog if catalog is not None else load_knowledge_sources()

        documents: list[KnowledgeDocument] = []
        source_notices: list[dict[str, str]] = []

        for source in catalog.enabled_sources:
            # Temporary repositories are removed after document ingestion.
            with TemporaryDirectory(prefix="architera-knowledge-") as temp:
                root = Path(temp)

                revision = self._fetch_repository(
                    source=source,
                    destination=root,
                )

                license_text = self._read_license(
                    root=root,
                    source=source,
                )

                source_documents = self.loader.load(
                    root=root,
                    source=source,
                    revision=revision,
                )

                if not source_documents:
                    raise KnowledgeSyncError(f"No knowledge documents found for {source.id}.")

                documents.extend(source_documents)

                source_notices.append(
                    {
                        "source_id": source.id,
                        "repository": source.repository,
                        "revision": revision,
                        "license": source.license,
                        "license_text": license_text,
                        "notice": self._read_notice(root),
                    }
                )

        # Publish only after all enabled sources have been processed.
        self._write_cache(
            documents=documents,
            source_notices=source_notices,
        )

        return documents

    def _fetch_repository(
        self,
        source: KnowledgeSource,
        destination: Path,
    ) -> str:
        """Fetch a source revision without downloading its full history."""

        # Support the current remote HEAD or an explicitly pinned commit.
        # Do not accept arbitrary Git revision expressions.
        if source.revision != "HEAD" and COMMIT_PATTERN.fullmatch(source.revision) is None:
            raise KnowledgeSyncError(f"Invalid Git revision for knowledge source {source.id}.")

        self._run_git(
            destination,
            "init",
            "--quiet",
            "--template=",
        )

        self._run_git(
            destination,
            "fetch",
            "--depth",
            "1",
            "--no-tags",
            "--no-recurse-submodules",
            "--",
            source.repository,
            source.revision,
        )

        revision = self._run_git(
            destination,
            "rev-parse",
            "FETCH_HEAD",
        )

        if COMMIT_PATTERN.fullmatch(revision) is None:
            raise KnowledgeSyncError(f"Cannot determine revision for knowledge source {source.id}.")

        if source.revision != "HEAD" and revision != source.revision:
            raise KnowledgeSyncError(
                f"Fetched revision does not match knowledge source {source.id}."
            )

        # Checkout files without initializing submodules or executing
        # repository-provided scripts.
        self._run_git(
            destination,
            "checkout",
            "--quiet",
            "--detach",
            revision,
        )

        return revision

    @staticmethod
    def _run_git(
        root: Path,
        *args: str,
    ) -> str:
        """Execute a restricted, non-interactive Git command."""

        # Disable inherited Git overrides and external Git configuration.
        environment = {
            key: value for key, value in os.environ.items() if not key.startswith("GIT_")
        }

        environment.update(
            {
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_LFS_SKIP_SMUDGE": "1",
            }
        )

        try:
            result = subprocess.run(
                [
                    "git",
                    "-c",
                    f"core.hooksPath={os.devnull}",
                    "-c",
                    "credential.helper=",
                    "-c",
                    "protocol.allow=never",
                    "-c",
                    "protocol.https.allow=always",
                    "-c",
                    "submodule.recurse=false",
                    *args,
                ],
                cwd=root,
                env=environment,
                capture_output=True,
                text=True,
                check=True,
                timeout=GIT_TIMEOUT,
            )

        except (
            OSError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ):
            raise KnowledgeSyncError(
                "Git operation failed during knowledge synchronization."
            ) from None

        return result.stdout.strip()

    @staticmethod
    def _read_license(
        root: Path,
        source: KnowledgeSource,
    ) -> str:
        """Read the license and check its expected license family."""

        for filename in (
            "LICENSE",
            "LICENSE.txt",
            "LICENSE.md",
            "COPYING",
        ):
            path = root / filename

            if path.is_file() and not path.is_symlink():
                text = path.read_text(encoding="utf-8")

                normalized = " ".join(text.lower().split())

                # Basic license-family recognition.
                # This is not a comprehensive legal license audit.
                if source.license == "Apache-2.0":
                    matches = "apache license" in normalized and "version 2.0" in normalized

                elif source.license == "MIT":
                    matches = (
                        "permission is hereby granted" in normalized
                        and "the software is provided" in normalized
                    )

                else:
                    matches = False

                if not matches:
                    raise KnowledgeSyncError(
                        f"Unexpected license for knowledge source {source.id}."
                    )

                return text

        raise KnowledgeSyncError(f"Missing license for knowledge source {source.id}.")

    @staticmethod
    def _read_notice(root: Path) -> str:
        """Preserve an existing source attribution notice."""

        for filename in (
            "NOTICE",
            "NOTICE.txt",
            "NOTICE.md",
        ):
            path = root / filename

            if path.is_file() and not path.is_symlink():
                return path.read_text(encoding="utf-8")

        return ""

    def _write_cache(
        self,
        documents: list[KnowledgeDocument],
        source_notices: list[dict[str, str]],
    ) -> None:
        """Atomically publish the synchronized document cache."""

        directory = self.settings.knowledge_cache_dir.expanduser().resolve()

        directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        data = {
            "schema_version": 1,
            "sources": source_notices,
            "documents": [document.model_dump(mode="json") for document in documents],
        }

        # Write to a temporary file before replacing the previous cache.
        temporary_path: Path | None = None

        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=directory,
                delete=False,
            ) as file:
                temporary_path = Path(file.name)

                json.dump(
                    data,
                    file,
                    indent=2,
                    ensure_ascii=False,
                )

            os.replace(
                temporary_path,
                directory / DOCUMENTS_FILE,
            )

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
