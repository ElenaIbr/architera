"""Tests for external knowledge configuration."""

import pytest
from pydantic import ValidationError

from architera.knowledge.config import (
    KnowledgeSettings,
    load_knowledge_sources,
)
from architera.knowledge.models import KnowledgeSources


def test_load_knowledge_sources():
    catalog = load_knowledge_sources()

    assert catalog.schema_version == 1
    assert len(catalog.sources) == 3

    assert {source.id for source in catalog.sources} == {
        "android-official",
        "android-engineering",
        "android-ninja",
    }


def test_enabled_sources():
    catalog = load_knowledge_sources()

    assert len(catalog.enabled_sources) == 3

    catalog.sources[0].enabled = False

    assert len(catalog.enabled_sources) == 2


def test_duplicate_source_ids_are_rejected():
    catalog = load_knowledge_sources()

    data = catalog.model_dump()

    data["sources"].append(data["sources"][0])

    with pytest.raises(
        ValidationError,
        match="Knowledge source identifiers must be unique",
    ):
        KnowledgeSources.model_validate(data)


def test_knowledge_settings_defaults():
    settings = KnowledgeSettings(
        _env_file=None,
        knowledge_top_k=4,
        knowledge_max_context_bytes=12_000,
    )

    assert settings.knowledge_top_k == 4
    assert settings.knowledge_max_context_bytes == 12_000


def test_invalid_top_k_is_rejected():
    with pytest.raises(ValidationError):
        KnowledgeSettings(
            _env_file=None,
            knowledge_top_k=0,
        )


def test_knowledge_settings_from_environment(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_TOP_K", "6")

    settings = KnowledgeSettings(_env_file=None)

    assert settings.knowledge_top_k == 6
