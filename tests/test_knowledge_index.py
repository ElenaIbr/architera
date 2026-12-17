"""Tests for the local knowledge vector index."""

from unittest.mock import Mock

import pytest

from architera.knowledge.models import KnowledgeChunk

np = pytest.importorskip("numpy")

from architera.knowledge.index import KnowledgeIndex  # noqa: E402


@pytest.fixture
def chunks():
    return [
        KnowledgeChunk(
            id=f"chunk-{index}",
            document_id="document-1",
            source_id="android-official",
            repository="https://github.com/android/skills.git",
            revision="a" * 40,
            path="SKILL.md",
            license="Apache-2.0",
            trust_level="official",
            section="Architecture",
            chunk_index=index,
            content=content,
        )
        for index, content in enumerate(
            [
                "Android feature modularization.",
                "Dependency injection with Hilt.",
            ]
        )
    ]


@pytest.fixture
def vectors():
    return np.array(
        [
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ],
        dtype=np.float32,
    )


@pytest.fixture
def provider(vectors):
    provider = Mock()
    provider.model_name = "test-embedding-model"
    provider.batch_size = 32
    provider.embed.return_value = vectors

    return provider


def test_build_index(chunks, provider, vectors):
    index = KnowledgeIndex.build(chunks, provider)

    assert index.size == 2
    assert index.dimensions == 3
    assert index.model_name == "test-embedding-model"

    np.testing.assert_array_equal(index.vectors, vectors)


def test_preserves_section_context(chunks, provider):
    KnowledgeIndex.build(chunks, provider)

    provider.embed.assert_called_once_with(
        [
            "Architecture\n\nAndroid feature modularization.",
            "Architecture\n\nDependency injection with Hilt.",
        ]
    )


def test_save_and_load_index(tmp_path, chunks, provider):
    original = KnowledgeIndex.build(chunks, provider)

    path = tmp_path / "index.npz"

    original.save(path)

    restored = KnowledgeIndex.load(path)

    assert restored.chunks == original.chunks
    assert restored.model_name == original.model_name
    assert restored.size == original.size

    np.testing.assert_array_equal(
        restored.vectors,
        original.vectors,
    )


def test_rejects_mismatched_vectors(chunks):
    with pytest.raises(ValueError, match="must match"):
        KnowledgeIndex(
            chunks=chunks,
            vectors=np.zeros((1, 384)),
            model_name="test-model",
        )


def test_rejects_empty_index(provider):
    with pytest.raises(ValueError):
        KnowledgeIndex.build([], provider)


def test_rejects_duplicate_chunks(chunks, vectors):
    with pytest.raises(ValueError, match="must be unique"):
        KnowledgeIndex(
            chunks=[chunks[0], chunks[0]],
            vectors=vectors,
            model_name="test-model",
        )


def test_rejects_non_finite_vectors(chunks):
    with pytest.raises(ValueError, match="finite"):
        KnowledgeIndex(
            chunks=chunks,
            vectors=np.full((2, 384), np.nan),
            model_name="test-model",
        )


def test_builds_embeddings_in_batches(chunks, provider, vectors):
    provider.batch_size = 1

    provider.embed.side_effect = [
        vectors[0:1],
        vectors[1:2],
    ]

    index = KnowledgeIndex.build(chunks, provider)

    assert provider.embed.call_count == 2

    np.testing.assert_array_equal(index.vectors, vectors)
