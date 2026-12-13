"""Data models for modernization implementation tickets."""

from typing import Literal

from pydantic import BaseModel, Field


class ModernizationTicket(BaseModel):
    """Represents an actionable software engineering task."""

    id: str = Field(description="Unique ticket identifier.")

    initiative_id: str = Field(description="Identifier of the parent modernization initiative.")

    title: str = Field(description="Concise and actionable ticket title.")

    description: str = Field(description="Technical context and purpose of the task.")

    scope: list[str] = Field(description="Changes included in the task.")

    out_of_scope: list[str] = Field(description="Changes explicitly excluded from the task.")

    implementation_steps: list[str] = Field(description="Suggested technical implementation steps.")

    deliverables: list[str] = Field(
        description="Concrete artifacts or outcomes expected from completing the task."
    )

    acceptance_criteria: list[str] = Field(
        description="Specific, measurable and verifiable "
        "conditions for accepting the completed task."
    )

    testing_requirements: list[str] = Field(
        description="Required tests and verification activities."
    )

    affected_files: list[str] = Field(
        description="Known existing files potentially affected by the task."
    )

    priority: Literal["critical", "high", "medium", "low"]

    estimated_effort: Literal["small", "medium", "large"]

    dependencies: list[str] = Field(description="Identifiers of prerequisite tickets.")

    evidence: list[str] = Field(description="Repository facts supporting the task.")

    risks: list[str] = Field(description="Potential implementation risks.")

    assumptions: list[str] = Field(description="Unverified assumptions requiring confirmation.")
