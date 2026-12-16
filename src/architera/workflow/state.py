"""Shared state for strategic and scoped modernization workflows."""

from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.scoped import (
    BatchEvaluationResult,
    EvaluationIssue,
    IndividualEvaluationResult,
)
from architera.models.investigation.result import InvestigationResult
from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.draft_batch import DraftTicketBatch
from architera.models.ticket.refined import RefinedTicket
from architera.models.ticket.refined_batch import RefinedTicketBatch

# Possible lifecycle states of a scoped modernization workflow.
ScopedWorkflowStatus = Literal[
    "running",
    "unresolved_scope",
    "no_actionable_changes",
    "source_access_required",
    "ready_for_review",
    "human_review_required",
    "revision_limit_reached",
]


# Supported actions when a ticket requires additional work.
RevisionAction = Literal[
    "reinvestigate",
    "revise_ticket",
]


class RevisionRecord(TypedDict):
    """Record a single revision attempt and its evaluation results.

    Stores revision metadata without raw model responses
    or repository source content.
    """

    ticket_id: str
    revision_number: int
    action: RevisionAction
    reason: str
    triggered_by: Literal["individual", "batch"]
    previous_evaluation_passed: bool
    batch_passed: bool | None
    evaluation_passed: bool | None
    new_evidence: bool | None


class StrategicWorkflowState(TypedDict):
    """State for architecture analysis and strategic modernization.

    Contains repository information and the results required
    to generate a global modernization roadmap.

    Does not contain scoped planning, ticket processing,
    investigation or revision state.
    """

    # Repository information and data transmission permissions.

    snapshot: RepositorySnapshot
    allow_structural_summary: bool

    # Results populated during strategic workflow execution.
    # These keys do not exist before their corresponding nodes complete.

    analysis: NotRequired[ArchitectureAnalysis]
    roadmap: NotRequired[ModernizationRoadmap]


class ScopedWorkflowState(StrategicWorkflowState):
    """State for scoped, evidence-grounded modernization.

    Extends the strategic workflow state with feature-specific
    planning, source investigation, ticket generation,
    evaluation and revision management.
    """

    # Repository access and user modernization request.

    repository_root: Path
    request: ModernizationRequest
    allow_source_access: bool

    # Scoped iteration planning.
    # Populated progressively by the planning nodes.

    scope: NotRequired[ResolvedScope]
    plan: NotRequired[ScopedModernizationPlan]
    draft_batch: NotRequired[DraftTicketBatch]

    # Individual ticket processing.
    # Results are indexed by their corresponding ticket identifiers.

    investigations: dict[str, InvestigationResult]
    refined_tickets: dict[str, RefinedTicket]
    individual_evaluations: dict[str, IndividualEvaluationResult]

    # Batch quality evaluation.
    # Represents the assembled ticket batch and its overall evaluation.

    refined_batch: NotRequired[RefinedTicketBatch | None]
    batch_evaluation: NotRequired[BatchEvaluationResult | None]

    # Ticket scheduling.
    # Tracks tickets waiting for processing and the currently selected ticket.

    pending_ticket_ids: list[str]
    current_ticket_id: str | None

    # Evaluation-driven corrections.
    # Stores feedback, scheduled revision actions and revision history.

    revision_feedback: dict[str, list[EvaluationIssue]]
    revision_actions: dict[str, RevisionAction]
    revision_history: list[RevisionRecord]

    # Global revision budget.
    # Limits the number of repeated investigation or refinement attempts.

    max_revisions: int
    revision_count: int

    # Workflow lifecycle.
    # Tracks the current workflow status and the reason for termination.

    status: ScopedWorkflowStatus
    termination_reason: str | None
