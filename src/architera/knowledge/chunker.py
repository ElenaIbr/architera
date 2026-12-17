"""Split engineering knowledge documents into retrievable text chunks."""

import hashlib
import re
from collections.abc import Callable

from architera.knowledge.config import KnowledgeSettings
from architera.knowledge.models import (
    KnowledgeChunk,
    KnowledgeDocument,
)

HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+)$")

CODE_FENCE_PATTERN = re.compile(r"^\s*(`{3,}|~{3,})")


class KnowledgeChunker:
    """Split Markdown documents while preserving section context.

    Supports character-based chunking with overlapping fragments
    and optional token-based validation for embedding models.
    """

    def __init__(
        self,
        settings: KnowledgeSettings | None = None,
        *,
        token_counter: Callable[[str], int] | None = None,
        max_tokens: int | None = None,
    ) -> None:
        self.settings = settings if settings is not None else KnowledgeSettings()

        self.chunk_size = self.settings.knowledge_chunk_size
        self.chunk_overlap = self.settings.knowledge_chunk_overlap

        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("Knowledge chunk overlap must be smaller than chunk size.")

        # Token-aware validation is optional.
        # Both parameters must be provided together.
        if (token_counter is None) != (max_tokens is None):
            raise ValueError("Token counter and token limit must be provided together.")

        if max_tokens is not None and max_tokens < 1:
            raise ValueError("Token limit must be positive.")

        self.token_counter = token_counter
        self.max_tokens = max_tokens

    def chunk(
        self,
        documents: list[KnowledgeDocument],
    ) -> list[KnowledgeChunk]:
        """Split multiple knowledge documents into retrievable chunks."""

        chunks: list[KnowledgeChunk] = []

        for document in documents:
            chunks.extend(self.chunk_document(document))

        return chunks

    def chunk_document(
        self,
        document: KnowledgeDocument,
    ) -> list[KnowledgeChunk]:
        """Split one document while preserving source metadata."""

        chunks: list[KnowledgeChunk] = []

        # Split the document into logical Markdown sections.
        sections = self._split_sections(document.content)

        for section, content in sections:
            # First split by character count, keeping overlapping context.
            fragments = self._split_text(content)

            # Then ensure each fragment fits the embedding token budget.
            bounded_fragments = [
                bounded_fragment
                for fragment in fragments
                for bounded_fragment in self._fit_token_budget(
                    section,
                    fragment,
                )
            ]

            for fragment in bounded_fragments:
                chunk_index = len(chunks)

                # Generate a deterministic identifier based on the
                # document, section, fragment position and content.
                identity = f"{document.id}:{section}:{chunk_index}:{fragment}"

                chunk_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()

                # Preserve the original source metadata for attribution
                # and traceability during knowledge retrieval.
                chunks.append(
                    KnowledgeChunk(
                        id=chunk_id,
                        document_id=document.id,
                        source_id=document.source_id,
                        repository=document.repository,
                        revision=document.revision,
                        path=document.path,
                        license=document.license,
                        trust_level=document.trust_level,
                        section=section,
                        chunk_index=chunk_index,
                        content=fragment,
                    )
                )

        return chunks

    @staticmethod
    def _split_sections(
        content: str,
    ) -> list[tuple[str, str]]:
        """Split Markdown content by headings.

        Preserve hierarchical section names and treat headings
        inside fenced code blocks as regular source content.
        """

        sections: list[tuple[str, str]] = []

        heading_stack: list[tuple[int, str]] = []

        current_section = "Introduction"
        current_lines: list[str] = []

        active_fence: str | None = None

        for line in content.splitlines():
            fence = CODE_FENCE_PATTERN.match(line)

            # Track whether the current line belongs to a fenced
            # code block so that code comments are not mistaken
            # for Markdown headings.
            if fence:
                marker = fence.group(1)

                if active_fence is None:
                    active_fence = marker

                elif (
                    marker[0] == active_fence[0]
                    and len(marker) >= len(active_fence)
                    and not line.strip()[len(marker) :].strip()
                ):
                    active_fence = None

                current_lines.append(line)
                continue

            heading = HEADING_PATTERN.match(line) if active_fence is None else None

            if heading:
                section_content = "\n".join(current_lines).strip()

                # Finish the previous section before starting a new one.
                if section_content:
                    sections.append((current_section, section_content))

                level = len(heading.group(1))
                title = heading.group(2).strip()

                # Remove previous headings at the same or deeper level
                # to preserve the correct Markdown hierarchy.
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()

                heading_stack.append((level, title))

                # Example:
                # Architecture > Modularization > Dependencies
                current_section = " > ".join(title for _, title in heading_stack)

                current_lines = []

            else:
                current_lines.append(line)

        # Preserve the final section after processing all lines.
        remaining = "\n".join(current_lines).strip()

        if remaining:
            sections.append((current_section, remaining))

        return sections

    def _split_text(self, text: str) -> list[str]:
        """Split large sections into bounded overlapping fragments.

        Prefer natural paragraph and word boundaries instead of
        splitting text at an arbitrary character position.
        """

        text = text.strip()

        fragments: list[str] = []

        start = 0

        while start < len(text):
            end = min(
                start + self.chunk_size,
                len(text),
            )

            if end < len(text):
                # Search for a natural boundary in the second half
                # of the current fragment.
                minimum_boundary = start + self.chunk_size // 2

                boundary = text.rfind(
                    "\n\n",
                    minimum_boundary,
                    end,
                )

                # If no paragraph boundary exists, try a word boundary.
                if boundary == -1:
                    boundary = text.rfind(
                        " ",
                        minimum_boundary,
                        end,
                    )

                if boundary > start:
                    end = boundary

            fragment = text[start:end].strip()

            if fragment:
                fragments.append(fragment)

            if end >= len(text):
                break

            # Preserve overlapping content between consecutive
            # fragments while ensuring that the loop always advances.
            start = max(
                start + 1,
                end - self.chunk_overlap,
            )

        return fragments

    def _fit_token_budget(
        self,
        section: str,
        content: str,
    ) -> list[str]:
        """Split fragments that exceed the embedding model's token limit.

        The token counter is injected by the caller so that the chunker
        does not depend on a specific embedding model or tokenizer.
        """

        # Preserve the original character-based behavior when
        # token-aware chunking has not been configured.
        if self.token_counter is None or self.max_tokens is None:
            return [content]

        # Count both the section heading and the actual content,
        # because both will be included in the embedding input.
        embedding_text = f"{section}\n\n{content}"

        if self.token_counter(embedding_text) <= self.max_tokens:
            return [content]

        # A fragment that cannot be split any further indicates
        # that the section context or minimum content is too large.
        if len(content) <= 1:
            raise ValueError("Knowledge section cannot fit within the embedding token limit.")

        # Split oversized fragments near their midpoint.
        midpoint = len(content) // 2

        boundary = content.rfind(
            " ",
            midpoint // 2,
            midpoint,
        )

        # Use a character boundary when no suitable word boundary exists.
        if boundary <= 0:
            boundary = midpoint

        left = content[:boundary].strip()
        right = content[boundary:].strip()

        # Recursively validate both fragments until each fits
        # the embedding model's input token limit.
        return [
            fragment
            for part in (left, right)
            if part
            for fragment in self._fit_token_budget(
                section,
                part,
            )
        ]
