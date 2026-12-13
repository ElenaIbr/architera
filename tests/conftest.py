"""Shared, offline fixtures based on an exported Messenger run."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.language_models.chat_models import BaseChatModel

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.result import EvaluationResult
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.batch import TicketBatch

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
def batch():
    return TicketBatch.model_validate_json((FIXTURES / "tickets.json").read_text(encoding="utf-8"))


@pytest.fixture
def evaluation():
    return EvaluationResult.model_validate_json(
        (FIXTURES / "evaluation.json").read_text(encoding="utf-8")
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


@pytest.fixture
def workflow_state(snapshot, analysis, roadmap, initiative, batch, evaluation):
    return {
        "snapshot": snapshot,
        "analysis": analysis,
        "roadmap": roadmap,
        "selected_initiative": initiative,
        "ticket_batch": batch,
        "evaluation": evaluation,
        "completed_ids": set(),
        "status": "ready_for_review",
        "revision_count": 0,
        "max_revisions": 2,
    }
