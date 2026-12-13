"""Shared state for the modernization workflow."""

from typing import Literal, NotRequired, TypedDict

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.result import EvaluationResult
from architera.models.roadmap.initiative import ModernizationInitiative
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.batch import TicketBatch

WorkflowStatus = Literal[
    "running",
    "no_actionable_initiatives",
    "ready_for_review",
    "revision_limit_reached",
]


class WorkflowState(TypedDict):
    """State shared between modernization workflow nodes."""

    # Input
    snapshot: RepositorySnapshot
    completed_ids: set[str]
    max_revisions: int

    # Architecture analysis
    analysis: NotRequired[ArchitectureAnalysis]

    # Modernization planning
    roadmap: NotRequired[ModernizationRoadmap]
    selected_initiative: NotRequired[ModernizationInitiative | None]

    # Ticket generation and evaluation
    ticket_batch: NotRequired[TicketBatch]
    evaluation: NotRequired[EvaluationResult]

    # Revision control
    revision_count: int

    # Workflow status
    status: WorkflowStatus
