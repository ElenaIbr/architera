"""Semantic retrieval of relevant engineering knowledge."""

from dataclasses import dataclass
from fnmatch import fnmatchcase

import numpy as np

from architera.knowledge.config import KnowledgeSettings
from architera.knowledge.embeddings import LocalEmbeddingProvider
from architera.knowledge.index import KnowledgeIndex
from architera.knowledge.models import KnowledgeChunk


@dataclass(frozen=True)
class KnowledgeMatch:
    """A retrieved knowledge chunk and its similarity score."""

    chunk: KnowledgeChunk
    score: float


class KnowledgeRetriever:
    """Retrieve relevant and diverse engineering knowledge."""

    def __init__(
        self,
        index: KnowledgeIndex,
        provider: LocalEmbeddingProvider,
        settings: KnowledgeSettings | None = None,
    ) -> None:
        self.index = index
        self.provider = provider

        self.settings = settings if settings is not None else KnowledgeSettings()

        if index.model_name != provider.model_name:
            raise ValueError("Knowledge index and embedding model do not match.")

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        *,
        path_patterns: list[str] | None = None,
    ) -> list[KnowledgeMatch]:
        """Retrieve relevant chunks within optional topic boundaries."""

        if not query.strip():
            raise ValueError("Knowledge search query must not be empty.")

        limit = top_k if top_k is not None else self.settings.knowledge_top_k

        if limit < 1:
            raise ValueError("Knowledge retrieval limit must be positive.")

        # Identify documents that match the requested technical topic.
        candidate_indices = [
            index
            for index, chunk in enumerate(self.index.chunks)
            if self._matches_paths(chunk, path_patterns)
        ]

        if not candidate_indices:
            return []

        query_vector = self.provider.embed_query(query)

        if query_vector.shape != (self.index.dimensions,):
            raise ValueError("Query and knowledge index dimensions do not match.")

        if not np.isfinite(query_vector).all():
            raise ValueError("Query embedding must contain finite values.")

        # Compare the query only with eligible knowledge chunks.
        candidate_vectors = self.index.vectors[candidate_indices]

        scores = candidate_vectors @ query_vector

        ranked_indices = np.argsort(
            -scores,
            kind="stable",
        )

        matches: list[KnowledgeMatch] = []

        seen_sections: set[tuple[str, str, str]] = set()

        for ranked_index in ranked_indices:
            original_index = candidate_indices[ranked_index]

            chunk = self.index.chunks[original_index]

            section_key = (
                chunk.source_id,
                chunk.path,
                chunk.section,
            )

            # Avoid returning several fragments from the same
            # document section when other relevant sections exist.
            if section_key in seen_sections:
                continue

            seen_sections.add(section_key)

            matches.append(
                KnowledgeMatch(
                    chunk=chunk,
                    score=float(scores[ranked_index]),
                )
            )

            if len(matches) >= limit:
                break

        return matches

    @staticmethod
    def _matches_paths(
        chunk: KnowledgeChunk,
        patterns: list[str] | None,
    ) -> bool:
        """Determine whether a chunk matches allowed document paths."""

        if patterns is None:
            return True

        return any(
            fnmatchcase(
                chunk.path.lower(),
                pattern.lower(),
            )
            for pattern in patterns
        )
