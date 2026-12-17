"""Build bounded external knowledge context for language models."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from architera.knowledge.config import KnowledgeSettings
from architera.knowledge.query import KnowledgeQueryBuilder
from architera.models.planning.request import ModernizationRequest

if TYPE_CHECKING:
    from architera.knowledge.retriever import KnowledgeMatch, KnowledgeRetriever


class KnowledgeUnavailable(RuntimeError):
    """Safe diagnostic for an explicitly requested local knowledge base."""


def retrieve_knowledge(request: ModernizationRequest | None) -> str:
    """Open an existing cache only. Synchronization is a separate CLI operation."""
    try:
        from architera.knowledge.embeddings import LocalEmbeddingProvider
        from architera.knowledge.index import INDEX_FILENAME, KnowledgeIndex
        from architera.knowledge.retriever import KnowledgeRetriever

        settings = KnowledgeSettings()
        index = KnowledgeIndex.load(settings.knowledge_cache_dir.expanduser() / INDEX_FILENAME)
        if index.model_name != settings.knowledge_embedding_model:
            raise KnowledgeUnavailable(
                "Knowledge index model mismatch. Run 'architera knowledge sync --from-cache'."
            )
        provider = LocalEmbeddingProvider(settings, local_files_only=True)
        if provider.model.get_embedding_dimension() != index.dimensions:
            raise KnowledgeUnavailable(
                "Knowledge index dimensions differ. Run 'architera knowledge sync --from-cache'."
            )
        retriever = KnowledgeRetriever(index, provider, settings)
        return KnowledgeContextBuilder(retriever).build(
            goal=request.goal if request else None,
            focus=request.focus if request else None,
        )
    except KnowledgeUnavailable:
        raise
    except ImportError:
        raise KnowledgeUnavailable(
            "Missing knowledge dependencies. Install 'architera[knowledge]' "
            "and run 'architera knowledge sync'."
        ) from None
    except FileNotFoundError:
        raise KnowledgeUnavailable(
            "Missing local index or embedding model. Run 'architera knowledge sync'."
        ) from None
    except Exception:
        raise KnowledgeUnavailable(
            "Cannot use the local knowledge index or cached embedding model. "
            "Check knowledge settings and run 'architera knowledge sync' to rebuild."
        ) from None


def knowledge_variants(context: str):
    """Drop the lowest-priority complete entries first, retaining attribution."""
    yield context, 0
    entries = json.loads(
        context.removeprefix("\n\n<external_knowledge>\n").removesuffix("\n</external_knowledge>")
    )["results"]
    for omitted in range(1, len(entries)):
        yield KnowledgeContextBuilder._serialize(entries[:-omitted]), omitted
    yield "", len(entries)


class KnowledgeContextBuilder:
    """Build compact, source-attributed external knowledge context."""

    def __init__(
        self,
        retriever: KnowledgeRetriever,
        query_builder: KnowledgeQueryBuilder | None = None,
        settings: KnowledgeSettings | None = None,
    ) -> None:
        self.retriever = retriever

        self.query_builder = query_builder if query_builder is not None else KnowledgeQueryBuilder()

        self.settings = settings if settings is not None else retriever.settings

    def build(
        self,
        goal: str | None = None,
        focus: str | None = None,
    ) -> str:
        """Retrieve relevant knowledge within the configured context budget."""

        queries = self.query_builder.build(
            goal=goal,
            focus=focus,
        )

        matches_by_topic: list[list[KnowledgeMatch]] = []

        for query in queries:
            matches = self.retriever.retrieve(
                query=query.query,
                top_k=self.settings.knowledge_top_k,
                path_patterns=query.path_patterns,
            )

            matches_by_topic.append(matches)

        selected: list[dict] = []

        seen_sections: set[tuple[str, str, str]] = set()

        # Interleave results from different technical topics.
        # This prevents one topic from consuming the entire context budget.
        for rank in range(self.settings.knowledge_top_k):
            for matches in matches_by_topic:
                if rank >= len(matches):
                    continue

                match = matches[rank]
                chunk = match.chunk

                section_key = (
                    chunk.source_id,
                    chunk.path,
                    chunk.section,
                )

                if section_key in seen_sections:
                    continue

                entry = self._build_entry(match)

                candidate_context = self._serialize([*selected, entry])

                # Check the complete serialized UTF-8 size,
                # including metadata and surrounding context tags.
                if (
                    len(candidate_context.encode("utf-8"))
                    > self.settings.knowledge_max_context_bytes
                ):
                    continue

                selected.append(entry)
                seen_sections.add(section_key)

                if len(selected) >= self.settings.knowledge_top_k:
                    return self._serialize(selected)

        if not selected:
            return ""

        return self._serialize(selected)

    @staticmethod
    def _build_entry(match: KnowledgeMatch) -> dict:
        """Preserve retrieved content and its original source attribution."""

        chunk = match.chunk

        return {
            "id": chunk.id,
            "source_id": chunk.source_id,
            "repository": chunk.repository,
            "revision": chunk.revision,
            "path": chunk.path,
            "section": chunk.section,
            "license": chunk.license,
            "trust_level": chunk.trust_level,
            "similarity": round(match.score, 4),
            "content": chunk.content,
        }

    @staticmethod
    def _serialize(entries: list[dict]) -> str:
        """Serialize external knowledge separately from repository evidence."""

        payload = {
            "knowledge_type": "external_engineering_guidance",
            "results": entries,
        }

        data = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        )

        # Prevent external content from introducing literal
        # context boundary tags.
        data = data.replace("<", "\\u003c").replace(">", "\\u003e")

        return f"\n\n<external_knowledge>\n{data}\n</external_knowledge>"
