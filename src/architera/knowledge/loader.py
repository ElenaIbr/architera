"""Load Markdown documents from external knowledge sources."""

import hashlib
from pathlib import Path, PurePosixPath

from architera.knowledge.models import (
    KnowledgeDocument,
    KnowledgeSource,
)

MAX_DOCUMENT_BYTES = 512_000


class KnowledgeDocumentLoader:
    """Load permitted Markdown documents from a local knowledge source."""

    def load(
        self,
        root: Path,
        source: KnowledgeSource,
        revision: str,
    ) -> list[KnowledgeDocument]:
        """Load documents matching the configured inclusion patterns."""

        root = root.expanduser().resolve(strict=True)

        if not root.is_dir():
            raise NotADirectoryError(root)

        documents: list[KnowledgeDocument] = []

        # Collect matching paths without loading the same document twice.
        matched_paths: set[Path] = set()

        for pattern in source.include:
            self._validate_pattern(pattern)

            matched_paths.update(root.glob(pattern))

        # Deterministic ordering keeps ingestion reproducible.
        for path in sorted(matched_paths):
            if not self._is_safe_document(root, path):
                continue

            document = self._load_document(
                root=root,
                path=path,
                source=source,
                revision=revision,
            )

            if document is not None:
                documents.append(document)

        return documents

    @staticmethod
    def _validate_pattern(pattern: str) -> None:
        """Reject inclusion patterns that may escape the source directory."""

        path = PurePosixPath(pattern)

        if not pattern.strip() or path.is_absolute() or ".." in path.parts or "\\" in pattern:
            raise ValueError("Invalid knowledge source inclusion pattern.")

    @staticmethod
    def _is_safe_document(
        root: Path,
        path: Path,
    ) -> bool:
        """Accept only regular Markdown files within the source root."""

        if path.suffix.lower() != ".md":
            return False

        relative_path = path.relative_to(root)

        # Reject symbolic links in any document path component.
        current = root

        for part in relative_path.parts:
            current = current / part

            if current.is_symlink():
                return False

        if not path.is_file():
            return False

        return path.resolve().is_relative_to(root)

    @staticmethod
    def _load_document(
        root: Path,
        path: Path,
        source: KnowledgeSource,
        revision: str,
    ) -> KnowledgeDocument | None:
        """Read a Markdown document and attach its source metadata."""

        relative_path = path.relative_to(root).as_posix()

        # Bound document size before passing it to later ingestion stages.
        with path.open("rb") as file:
            raw_content = file.read(MAX_DOCUMENT_BYTES + 1)

        if len(raw_content) > MAX_DOCUMENT_BYTES:
            raise ValueError(f"Knowledge document exceeds the maximum size: {relative_path}")

        content = raw_content.decode("utf-8").strip()

        # Empty documents do not provide useful engineering knowledge.
        if not content:
            return None

        # A document identifier remains stable for the same
        # source, revision and relative path.
        identity = f"{source.id}:{revision}:{relative_path}"

        document_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()

        return KnowledgeDocument(
            id=document_id,
            source_id=source.id,
            repository=source.repository,
            revision=revision,
            path=relative_path,
            license=source.license,
            trust_level=source.trust_level,
            content=content,
        )
