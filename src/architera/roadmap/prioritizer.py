"""Deterministic prioritization of modernization initiatives."""

from architera.models.roadmap.initiative import ModernizationInitiative
from architera.models.roadmap.roadmap import ModernizationRoadmap

PRIORITY_ORDER = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}

EFFORT_ORDER = {
    "small": 0,
    "medium": 1,
    "large": 2,
}


class InitiativePrioritizer:
    """Select actionable initiatives based on priority and dependencies."""

    def prioritize(
        self,
        roadmap: ModernizationRoadmap,
        completed_ids: set[str] | None = None,
    ) -> list[ModernizationInitiative]:
        """Return available initiatives in execution priority order."""
        completed = completed_ids or set()

        initiatives = [initiative for phase in roadmap.phases for initiative in phase.initiatives]

        available = [
            initiative
            for initiative in initiatives
            if initiative.id not in completed and set(initiative.dependencies).issubset(completed)
        ]

        return sorted(
            available,
            key=lambda initiative: (
                PRIORITY_ORDER[initiative.priority],
                EFFORT_ORDER[initiative.estimated_effort],
                initiative.id,
            ),
        )

    def select_next(
        self,
        roadmap: ModernizationRoadmap,
        completed_ids: set[str] | None = None,
    ) -> ModernizationInitiative | None:
        """Select the highest-priority available initiative."""
        available = self.prioritize(
            roadmap,
            completed_ids,
        )

        return available[0] if available else None
