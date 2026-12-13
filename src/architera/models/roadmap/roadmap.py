"""Data models and validation for modernization roadmaps."""

from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import BaseModel, Field, model_validator

from architera.models.roadmap.phase import RoadmapPhase


class ModernizationRoadmap(BaseModel):
    """Represents a validated repository modernization strategy."""

    summary: str = Field(description="Overview of the proposed modernization strategy.")

    objectives: list[str] = Field(description="Primary technical objectives of modernization.")

    phases: list[RoadmapPhase] = Field(description="Logical phases of repository modernization.")

    assumptions: list[str] = Field(description="Assumptions underlying the proposed roadmap.")

    risks: list[str] = Field(description="Potential risks associated with modernization.")

    success_criteria: list[str] = Field(
        description="Conditions for evaluating modernization success."
    )

    @model_validator(mode="after")
    def validate_roadmap(self) -> Self:
        """Validate identifiers and initiative dependencies."""
        phase_ids = [phase.id for phase in self.phases]

        if len(phase_ids) != len(set(phase_ids)):
            raise ValueError("Duplicate phase identifiers.")

        initiatives = [initiative for phase in self.phases for initiative in phase.initiatives]

        initiative_ids = [initiative.id for initiative in initiatives]

        if len(initiative_ids) != len(set(initiative_ids)):
            raise ValueError("Duplicate initiative identifiers.")

        known_ids = set(initiative_ids)

        for initiative in initiatives:
            unknown_dependencies = set(initiative.dependencies) - known_ids

            if unknown_dependencies:
                raise ValueError(
                    f"Initiative {initiative.id} has unknown "
                    f"dependencies: {sorted(unknown_dependencies)}"
                )

            if initiative.id in initiative.dependencies:
                raise ValueError(f"Initiative {initiative.id} depends on itself.")

        dependency_graph = {
            initiative.id: set(initiative.dependencies) for initiative in initiatives
        }

        try:
            tuple(TopologicalSorter(dependency_graph).static_order())
        except CycleError as error:
            raise ValueError("Circular initiative dependencies detected.") from error

        return self
