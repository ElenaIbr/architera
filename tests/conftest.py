"""Shared, offline fixtures based on an exported Messenger run."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.language_models.chat_models import BaseChatModel

from architera.context.budget import ContextBudget
from architera.knowledge.config import KnowledgeSettings
from architera.llm.config import LLMSettings
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot


@pytest.fixture(autouse=True)
def offline_settings(monkeypatch):
    monkeypatch.setitem(KnowledgeSettings.model_config, "env_file", None)
    for key in KnowledgeSettings.model_fields:
        monkeypatch.delenv(key.upper(), raising=False)
    monkeypatch.setitem(ContextBudget.model_config, "env_file", None)
    for key in ContextBudget.model_fields:
        monkeypatch.delenv(f"CONTEXT_{key.upper()}", raising=False)
    monkeypatch.setitem(LLMSettings.model_config, "env_file", None)
    for field in LLMSettings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
        monkeypatch.delenv(field, raising=False)


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def snapshot():
    return RepositorySnapshot.model_validate_json(
        (FIXTURES / "snapshot.json").read_text(encoding="utf-8")
    )


@pytest.fixture
def analysis():
    return ArchitectureAnalysis.model_validate_json(
        (FIXTURES / "analysis.json").read_text(encoding="utf-8")
    )


@pytest.fixture
def roadmap():
    return ModernizationRoadmap.model_validate_json(
        (FIXTURES / "roadmap.json").read_text(encoding="utf-8")
    )


@pytest.fixture
def initiative(roadmap):
    return roadmap.phases[0].initiatives[0]


@pytest.fixture
def llm():
    return Mock(spec=BaseChatModel)


@pytest.fixture
def structured_llm(llm):
    return llm.with_structured_output.return_value
