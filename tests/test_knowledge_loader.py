"""Tests for external knowledge document loading."""

import pytest

from architera.knowledge.loader import (
    MAX_DOCUMENT_BYTES,
    KnowledgeDocumentLoader,
)
from architera.knowledge.models import KnowledgeSource

REVISION = "a" * 40


@pytest.fixture
def source():
    return KnowledgeSource(
        id="test-source",
        name="Test Android Knowledge",
        repository="https://github.com/example/skills.git",
        revision="HEAD",
        license="MIT",
        platform="android",
        trust_level="community",
        enabled=True,
        include=["**/SKILL.md"],
        topics=["architecture"],
    )


def test_load_markdown_document(tmp_path, source):
    content = "# Architecture\n\nPrefer explicit dependencies."

    (tmp_path / "SKILL.md").write_text(
        content,
        encoding="utf-8",
    )

    documents = KnowledgeDocumentLoader().load(
        tmp_path,
        source,
        REVISION,
    )

    assert len(documents) == 1

    document = documents[0]

    assert document.source_id == source.id
    assert document.path == "SKILL.md"
    assert document.revision == REVISION
    assert document.content == content


def test_repeated_load_produces_same_identifier(tmp_path, source):
    (tmp_path / "SKILL.md").write_text(
        "# Testing",
        encoding="utf-8",
    )

    loader = KnowledgeDocumentLoader()

    first = loader.load(tmp_path, source, REVISION)
    second = loader.load(tmp_path, source, REVISION)

    assert first[0].id == second[0].id


def test_empty_document_is_skipped(tmp_path, source):
    (tmp_path / "SKILL.md").write_text(
        "   ",
        encoding="utf-8",
    )

    documents = KnowledgeDocumentLoader().load(
        tmp_path,
        source,
        REVISION,
    )

    assert documents == []


def test_duplicate_matches_are_removed(tmp_path, source):
    source.include = [
        "SKILL.md",
        "**/SKILL.md",
    ]

    (tmp_path / "SKILL.md").write_text(
        "# Architecture",
        encoding="utf-8",
    )

    documents = KnowledgeDocumentLoader().load(
        tmp_path,
        source,
        REVISION,
    )

    assert len(documents) == 1


def test_non_markdown_files_are_excluded(tmp_path, source):
    source.include = ["**/*"]

    (tmp_path / "SKILL.md").write_text(
        "# Architecture",
        encoding="utf-8",
    )

    (tmp_path / "script.py").write_text(
        "print('example')",
        encoding="utf-8",
    )

    documents = KnowledgeDocumentLoader().load(
        tmp_path,
        source,
        REVISION,
    )

    assert len(documents) == 1
    assert documents[0].path == "SKILL.md"


def test_symbolic_links_are_excluded(tmp_path, source):
    outside = tmp_path / "outside.md"

    outside.write_text(
        "# External document",
        encoding="utf-8",
    )

    root = tmp_path / "source"
    root.mkdir()

    (root / "SKILL.md").symlink_to(outside)

    documents = KnowledgeDocumentLoader().load(
        root,
        source,
        REVISION,
    )

    assert documents == []


def test_parent_traversal_pattern_is_rejected(tmp_path, source):
    source.include = ["../*.md"]

    with pytest.raises(
        ValueError,
        match="Invalid knowledge source inclusion pattern",
    ):
        KnowledgeDocumentLoader().load(
            tmp_path,
            source,
            REVISION,
        )


def test_oversized_document_is_rejected(tmp_path, source):
    (tmp_path / "SKILL.md").write_bytes(b"a" * (MAX_DOCUMENT_BYTES + 1))

    with pytest.raises(
        ValueError,
        match="Knowledge document exceeds the maximum size",
    ):
        KnowledgeDocumentLoader().load(
            tmp_path,
            source,
            REVISION,
        )
