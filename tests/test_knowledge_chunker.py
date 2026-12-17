"""Tests for engineering knowledge chunking."""

import pytest

from architera.knowledge.chunker import KnowledgeChunker
from architera.knowledge.config import KnowledgeSettings
from architera.knowledge.models import KnowledgeDocument


@pytest.fixture
def document():
    return KnowledgeDocument(
        id="document-1",
        source_id="android-test",
        repository="https://github.com/example/skills.git",
        revision="a" * 40,
        path="SKILL.md",
        license="MIT",
        trust_level="community",
        content=(
            "# Architecture\n\n"
            "Prefer clear architecture boundaries.\n\n"
            "## Dependency Injection\n\n"
            "Use explicit constructor dependencies.\n\n"
            "## Testing\n\n"
            "Isolate business logic from external dependencies."
        ),
    )


def test_embedding_budget_counts_heading_and_recursively_splits_content(document):
    document.content = "# Topic\n\n" + "é" * 64
    chunks = KnowledgeChunker(token_counter=len, max_tokens=16).chunk_document(document)
    assert len(chunks) > 1
    assert "".join(chunk.content for chunk in chunks) == "é" * 64
    assert all(len(f"{chunk.section}\n\n{chunk.content}") <= 16 for chunk in chunks)
    with pytest.raises(ValueError, match="cannot fit"):
        KnowledgeChunker(token_counter=len, max_tokens=3).chunk_document(document)


def test_split_markdown_sections(document):
    chunks = KnowledgeChunker().chunk_document(document)

    assert len(chunks) == 3

    assert chunks[0].section == "Architecture"

    assert chunks[1].section == ("Architecture > Dependency Injection")

    assert chunks[2].section == "Architecture > Testing"


def test_preserve_source_metadata(document):
    chunks = KnowledgeChunker().chunk_document(document)

    for chunk in chunks:
        assert chunk.document_id == document.id
        assert chunk.source_id == document.source_id
        assert chunk.repository == document.repository
        assert chunk.revision == document.revision
        assert chunk.path == document.path
        assert chunk.license == document.license


def test_chunk_identifiers_are_deterministic(document):
    chunker = KnowledgeChunker()

    first = chunker.chunk_document(document)
    second = chunker.chunk_document(document)

    assert [chunk.id for chunk in first] == [chunk.id for chunk in second]


def test_large_sections_are_split(document):
    document.content = "# Architecture\n\n" + "Explicit dependencies improve testability. " * 100

    settings = KnowledgeSettings(
        _env_file=None,
        knowledge_chunk_size=500,
        knowledge_chunk_overlap=50,
    )

    chunks = KnowledgeChunker(settings).chunk_document(document)

    assert len(chunks) > 1

    assert all(len(chunk.content) <= 500 for chunk in chunks)


def test_invalid_overlap_is_rejected():
    settings = KnowledgeSettings(
        _env_file=None,
        knowledge_chunk_size=500,
        knowledge_chunk_overlap=500,
    )

    with pytest.raises(
        ValueError,
        match="overlap must be smaller",
    ):
        KnowledgeChunker(settings)


def test_headings_inside_code_blocks_are_not_sections(document):
    document.content = (
        "# Example\n\n```bash\n# This is a shell comment\necho hello\n```\n\nExample explanation."
    )

    chunks = KnowledgeChunker().chunk_document(document)

    assert len(chunks) == 1
    assert chunks[0].section == "Example"
    assert "# This is a shell comment" in chunks[0].content
