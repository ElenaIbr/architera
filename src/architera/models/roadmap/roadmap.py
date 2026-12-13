"""Data models for a comprehensive modernization roadmap."""

from graphlib import CycleError, TopologicalSorter

from pydantic import BaseModel, Field, model_validator

from architera.models.roadmap.coverage import RoadmapCoverage
from architera.models.roadmap.phase import RoadmapPhase


class ModernizationRoadmap(BaseModel):
    """Represents a comprehensive dependency-aware modernization roadmap."""

    summary: str = Field(description="High-level summary of the modernization strategy.")

    objectives: list[str] = Field(description="Strategic modernization objectives.")

    phases: list[RoadmapPhase] = Field(
        description="Ordered modernization phases and their initiatives."
    )

    coverage: list[RoadmapCoverage] = Field(
        description=("Explicit decisions addressing all assessed architectural areas.")
    )

    assumptions: list[str] = Field(description="Assumptions underlying the modernization strategy.")

    risks: list[str] = Field(description="Risks associated with the modernization roadmap.")

    success_criteria: list[str] = Field(
        description="Measurable criteria for successful modernization."
    )

    @model_validator(mode="after")
    def validate_roadmap(self) -> "ModernizationRoadmap":
        """Validate identifiers, dependencies and architecture coverage."""

        phase_ids = [phase.id for phase in self.phases]

        if len(phase_ids) != len(set(phase_ids)):
            raise ValueError("Roadmap phase identifiers must be unique.")

        initiatives = [initiative for phase in self.phases for initiative in phase.initiatives]

        initiative_ids = [initiative.id for initiative in initiatives]

        known_ids = set(initiative_ids)

        if len(initiative_ids) != len(known_ids):
            raise ValueError("Roadmap initiative identifiers must be unique.")

        dependency_graph: dict[str, set[str]] = {}

        for initiative in initiatives:
            dependencies = set(initiative.dependencies)

            if initiative.id in dependencies:
                raise ValueError(f"Initiative {initiative.id} cannot depend on itself.")

            unknown_dependencies = dependencies - known_ids

            if unknown_dependencies:
                raise ValueError(
                    f"Initiative {initiative.id} has unknown dependencies: "
                    f"{sorted(unknown_dependencies)}"
                )

            dependency_graph[initiative.id] = dependencies

        try:
            tuple(TopologicalSorter(dependency_graph).static_order())
        except CycleError as error:
            raise ValueError("Roadmap contains circular initiative dependencies.") from error

        area_ids = [entry.area_id for entry in self.coverage]

        if len(area_ids) != len(set(area_ids)):
            raise ValueError("Roadmap coverage area identifiers must be unique.")

        covered_initiative_ids: set[str] = set()

        for entry in self.coverage:
            if not entry.rationale.strip():
                raise ValueError(f"Coverage area {entry.area_id} requires a rationale.")

            referenced_ids = set(entry.initiative_ids)

            unknown_ids = referenced_ids - known_ids

            if unknown_ids:
                raise ValueError(
                    f"Coverage area {entry.area_id} references "
                    f"unknown initiatives: {sorted(unknown_ids)}"
                )

            if entry.decision == "included" and not referenced_ids:
                raise ValueError(
                    f"Included area {entry.area_id} must reference at least one initiative."
                )

            covered_initiative_ids.update(referenced_ids)

        uncovered_initiatives = known_ids - covered_initiative_ids

        if uncovered_initiatives:
            raise ValueError(
                "Roadmap contains initiatives without architecture coverage: "
                f"{sorted(uncovered_initiatives)}"
            )

        return self
