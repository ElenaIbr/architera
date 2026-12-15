"""Shared state for modernization workflows."""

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

ScopedWorkflowStatus = Literal[
    "running",
    "unresolved_scope",
    "no_actionable_changes",
    "source_access_required",
    "ready_for_review",
    "human_review_required",
    "revision_limit_reached",
]


RevisionAction = Literal[
    "reinvestigate",
    "revise_ticket",
]


class RevisionRecord(TypedDict):
    """One budgeted attempt, without model text or source content."""

    ticket_id: str
    revision_number: int
    action: RevisionAction
    reason: str
    triggered_by: Literal["individual", "batch"]
    previous_evaluation_passed: bool
    batch_passed: bool | None
    evaluation_passed: bool | None
    new_evidence: bool | None


class ScopedWorkflowState(TypedDict):
    """Shared state for scoped agentic modernization."""

    # Repository and user input

    snapshot: RepositorySnapshot
    repository_root: Path
    request: ModernizationRequest
    allow_source_access: bool
    allow_structural_summary: bool

    # Global architecture analysis

    analysis: NotRequired[ArchitectureAnalysis]
    roadmap: NotRequired[ModernizationRoadmap]

    # Scoped iteration planning

    scope: NotRequired[ResolvedScope]
    plan: NotRequired[ScopedModernizationPlan]
    draft_batch: NotRequired[DraftTicketBatch]

    # Individual ticket processing

    investigations: dict[str, InvestigationResult]
    refined_tickets: dict[str, RefinedTicket]
    individual_evaluations: dict[str, IndividualEvaluationResult]

    # Batch quality evaluation

    refined_batch: NotRequired[RefinedTicketBatch | None]
    batch_evaluation: NotRequired[BatchEvaluationResult | None]

    # Ticket scheduling

    pending_ticket_ids: list[str]
    current_ticket_id: str | None

    # Evaluation-driven corrections

    revision_feedback: dict[str, list[EvaluationIssue]]
    revision_actions: dict[str, RevisionAction]
    revision_history: list[RevisionRecord]

    max_revisions: int
    revision_count: int

    # Workflow lifecycle

    status: ScopedWorkflowStatus
    termination_reason: str | None
