"""Local vector index for engineering knowledge retrieval."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from architera.knowledge.embeddings import LocalEmbeddingProvider
from architera.knowledge.models import KnowledgeChunk

INDEX_SCHEMA_VERSION = 1
INDEX_FILENAME = "index.npz"


class KnowledgeIndex:
    """Store knowledge chunks and their corresponding semantic vectors."""

    def __init__(
        self,
        chunks: list[KnowledgeChunk],
        vectors: np.ndarray,
        model_name: str,
    ) -> None:
        if not chunks:
            raise ValueError("Knowledge index must contain at least one chunk.")

        if vectors.ndim != 2 or vectors.shape[1] == 0:
            raise ValueError("Knowledge vectors must form a non-empty matrix.")

        if len(chunks) != vectors.shape[0]:
            raise ValueError("The number of chunks and vectors must match.")

        if len({chunk.id for chunk in chunks}) != len(chunks):
            raise ValueError("Knowledge chunk identifiers must be unique.")

        if not np.isfinite(vectors).all():
            raise ValueError("Knowledge vectors must contain finite values.")

        self.chunks = list(chunks)
        self.vectors = vectors
        self.model_name = model_name

    @property
    def size(self) -> int:
        """Return the number of indexed knowledge chunks."""
        return len(self.chunks)

    @property
    def dimensions(self) -> int:
        """Return the dimensionality of each embedding vector."""
        return self.vectors.shape[1]

    @classmethod
    def build(
        cls,
        chunks: list[KnowledgeChunk],
        provider: LocalEmbeddingProvider,
    ) -> "KnowledgeIndex":
        """Generate semantic embeddings for knowledge chunks."""

        if not chunks:
            raise ValueError("Cannot build an index without knowledge chunks.")

        vector_batches: list[np.ndarray] = []

        batch_size = provider.batch_size

        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]

            # Include section headings to preserve the semantic context
            # that was separated from the content during chunking.
            texts = [f"{chunk.section}\n\n{chunk.content}" for chunk in batch]

            vectors = provider.embed(texts)

            vector_batches.append(vectors)

        # Combine individual batches into a single embedding matrix.
        matrix = np.concatenate(vector_batches, axis=0)

        return cls(
            chunks=chunks,
            vectors=matrix,
            model_name=provider.model_name,
        )

    def save(self, path: Path) -> None:
        """Persist vectors and chunk metadata in a single local file."""

        path.parent.mkdir(parents=True, exist_ok=True)

        metadata = {
            "schema_version": INDEX_SCHEMA_VERSION,
            "model_name": self.model_name,
            "chunks": [chunk.model_dump(mode="json") for chunk in self.chunks],
        }

        # Write to a temporary file first so an interrupted operation
        # does not leave a partially written knowledge index.
        temporary_path: Path | None = None

        try:
            with NamedTemporaryFile(
                dir=path.parent,
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)

                np.savez_compressed(
                    temporary_file,
                    vectors=self.vectors,
                    metadata=np.asarray(
                        json.dumps(
                            metadata,
                            ensure_ascii=False,
                        )
                    ),
                )

                temporary_file.flush()
                os.fsync(temporary_file.fileno())

            os.replace(temporary_path, path)

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path) -> "KnowledgeIndex":
        """Restore a previously generated knowledge index."""

        # Disable pickle deserialization for security.
        with np.load(path, allow_pickle=False) as data:
            vectors = data["vectors"]

            metadata = json.loads(data["metadata"].item())

        if metadata["schema_version"] != INDEX_SCHEMA_VERSION:
            raise ValueError("Unsupported knowledge index version.")

        chunks = [KnowledgeChunk.model_validate(chunk) for chunk in metadata["chunks"]]

        return cls(
            chunks=chunks,
            vectors=vectors,
            model_name=metadata["model_name"],
        )
