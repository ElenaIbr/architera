"""Data models for scoped modernization planning."""

from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import BaseModel, Field, model_validator


class PlannedChange(BaseModel):
    """Represents a modernization change within the selected scope."""

    id: str = Field(
        min_length=1,
        description="Unique identifier of the planned change.",
    )

    initiative_ids: list[str] = Field(
        description=(
            "Related initiative identifiers from an optional global "
            "modernization roadmap. Use an empty list when no roadmap "
            "is provided or no initiative is relevant."
        ),
    )

    title: str = Field(
        min_length=1,
        description="Concise title of the planned change.",
    )

    description: str = Field(
        min_length=1,
        description="Technical description of the proposed change.",
    )

    rationale: str = Field(
        min_length=1,
        description="Reason for including this change in the current iteration.",
    )

    expected_outcome: str = Field(
        min_length=1,
        description="Expected result after implementing the change.",
    )

    target_components: list[str] = Field(
        min_length=1,
        description="Repository-relative paths to relevant scope components.",
    )

    dependencies: list[str] = Field(
        description="Identifiers of prerequisite planned changes.",
    )

    evidence: list[str] = Field(
        min_length=1,
        description="Repository evidence supporting the proposed change.",
    )


class ScopedModernizationPlan(BaseModel):
    """Represents a focused modernization iteration."""

    title: str = Field(
        min_length=1,
        description="Title of the modernization iteration.",
    )

    summary: str = Field(
        min_length=1,
        description="Overview of the proposed modernization work.",
    )

    objective: str = Field(
        min_length=1,
        description="Main outcome of the current iteration.",
    )

    changes: list[PlannedChange] = Field(
        description="Related changes selected for the current iteration.",
    )

    deferred_changes: list[str] = Field(
        description="Relevant changes intentionally postponed.",
    )

    out_of_scope: list[str] = Field(
        description="Changes excluded from the current iteration.",
    )

    success_criteria: list[str] = Field(
        description="Verifiable conditions for completing the iteration.",
    )

    assumptions: list[str] = Field(
        description="Unverified assumptions affecting the plan.",
    )

    risks: list[str] = Field(
        description="Technical and architectural risks.",
    )

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        """Validate planned change identifiers and dependencies."""

        # Actionable plans must define observable success criteria.
        if self.changes and not any(criterion.strip() for criterion in self.success_criteria):
            raise ValueError("An actionable plan must contain success criteria.")

        change_ids = [change.id for change in self.changes]

        # Every planned change must have a unique identifier.
        if len(change_ids) != len(set(change_ids)):
            raise ValueError("Duplicate planned change identifiers.")

        known_ids = set(change_ids)

        for change in self.changes:
            # A change cannot be its own prerequisite.
            if change.id in change.dependencies:
                raise ValueError(f"Change {change.id} depends on itself.")

            # Dependencies must reference changes within this plan.
            unknown_dependencies = set(change.dependencies) - known_ids

            if unknown_dependencies:
                raise ValueError(
                    f"Change {change.id} has unknown dependencies: {sorted(unknown_dependencies)}"
                )

        # Build a directed dependency graph.
        dependency_graph = {change.id: set(change.dependencies) for change in self.changes}

        # Topological sorting verifies that changes can be executed
        # in a valid dependency order without circular prerequisites.
        try:
            tuple(TopologicalSorter(dependency_graph).static_order())

        except CycleError as error:
            raise ValueError("Circular planned change dependencies detected.") from error

        return self
