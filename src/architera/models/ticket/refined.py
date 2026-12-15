"""Evidence-grounded engineering ticket specifications."""

from typing import Literal

from pydantic import BaseModel, Field

from architera.models.ticket.draft import DraftTicket


class ImplementationStep(BaseModel):
    """A proposed engineering action supported by source evidence."""

    description: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class TicketSpecification(BaseModel):
    """Detailed specification generated from investigation evidence."""

    status: Literal[
        "ready",
        "needs_investigation",
        "blocked",
    ]

    description: str = Field(min_length=1)
    current_behavior: str = Field(min_length=1)
    expected_behavior: str = Field(min_length=1)

    scope: list[str]
    implementation_steps: list[ImplementationStep]

    affected_files: list[str]
    deliverables: list[str]
    acceptance_criteria: list[str]
    testing_requirements: list[str]

    constraints: list[str]
    out_of_scope: list[str]

    evidence_ids: list[str]
    assumptions: list[str]
    risks: list[str]
    blockers: list[str]
    open_questions: list[str]

    estimated_effort: Literal[
        "small",
        "medium",
        "large",
    ]


class RefinedTicket(BaseModel):
    """A ticket specification linked to its original draft."""

    draft: DraftTicket
    specification: TicketSpecification

    investigation_status: Literal[
        "completed",
        "partial",
        "insufficient_evidence",
    ]

    @property
    def id(self) -> str:
        """Return the original ticket identifier."""
        return self.draft.id

    @property
    def title(self) -> str:
        """Return the original ticket title."""
        return self.draft.title

    @property
    def dependencies(self) -> list[str]:
        """Preserve dependencies established during decomposition."""
        return self.draft.dependencies

    @property
    def initiative_ids(self) -> list[str]:
        """Preserve global roadmap traceability."""
        return self.draft.initiative_ids

    @property
    def planned_change_ids(self) -> list[str]:
        """Preserve scoped modernization traceability."""
        return self.draft.planned_change_ids

    @property
    def is_ready(self) -> bool:
        """Determine whether the ticket is ready for execution."""
        return self.specification.status == "ready"
