"""Data models for modernization ticket drafts."""

from typing import Literal

from pydantic import BaseModel, Field


class DraftTicket(BaseModel):
    """Represents an engineering task awaiting codebase investigation."""

    id: str = Field(
        min_length=1,
        description="Unique draft ticket identifier.",
    )

    planned_change_ids: list[str] = Field(
        min_length=1,
        description="Identifiers of related scoped modernization changes.",
    )

    initiative_ids: list[str] = Field(
        description="Initiative IDs from the referenced changes, or an empty list.",
    )

    title: str = Field(
        min_length=1,
        description="Concise and actionable ticket title.",
    )

    objective: str = Field(
        min_length=1,
        description="Technical objective of the proposed task.",
    )

    rationale: str = Field(
        min_length=1,
        description="Reason for including the task in the current iteration.",
    )

    task_type: Literal[
        "investigation",
        "implementation",
        "testing",
    ] = Field(
        description="Primary purpose of the engineering task.",
    )

    candidate_components: list[str] = Field(
        min_length=1,
        description=(
            "Repository-relative components that should be investigated before ticket refinement."
        ),
    )

    investigation_questions: list[str] = Field(
        min_length=1,
        description=("Technical questions to investigate using repository evidence."),
    )

    expected_outcome: str = Field(
        min_length=1,
        description="Expected result of completing the task.",
    )

    constraints: list[str] = Field(
        description="Technical and scope constraints.",
    )

    out_of_scope: list[str] = Field(
        description="Changes explicitly excluded from the task.",
    )

    dependencies: list[str] = Field(
        description="Identifiers of prerequisite draft tickets.",
    )

    priority: Literal[
        "critical",
        "high",
        "medium",
        "low",
    ]

    estimated_effort: Literal[
        "small",
        "medium",
        "large",
    ]

    evidence: list[str] = Field(
        min_length=1,
        description="Available evidence supporting the proposed task.",
    )

    assumptions: list[str] = Field(
        description="Assumptions requiring further verification.",
    )

    risks: list[str] = Field(
        description="Potential technical and implementation risks.",
    )
