"""Workflow nodes for continuous software modernization."""

from typing import Any

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.evaluation.evaluator import TicketEvaluator
from architera.roadmap.generator import RoadmapGenerator
from architera.roadmap.prioritizer import InitiativePrioritizer
from architera.ticket.generator import TicketGenerator
from architera.workflow.state import WorkflowState


class WorkflowNodes:
    """Coordinate modernization components through workflow nodes."""

    def __init__(
        self,
        analyzer: ArchitectureAnalyzer,
        roadmap_generator: RoadmapGenerator,
        prioritizer: InitiativePrioritizer,
        ticket_generator: TicketGenerator,
        evaluator: TicketEvaluator,
    ) -> None:
        self.analyzer = analyzer
        self.roadmap_generator = roadmap_generator
        self.prioritizer = prioritizer
        self.ticket_generator = ticket_generator
        self.evaluator = evaluator

    def analyze(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Analyze the current repository architecture."""
        analysis = self.analyzer.analyze(state["snapshot"])

        return {"analysis": analysis}

    def generate_roadmap(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Generate the repository modernization roadmap."""
        roadmap = self.roadmap_generator.generate(
            snapshot=state["snapshot"],
            analysis=state["analysis"],
        )

        return {"roadmap": roadmap}

    def select_initiative(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Select the highest-priority actionable initiative."""
        initiative = self.prioritizer.select_next(
            roadmap=state["roadmap"],
            completed_ids=state["completed_ids"],
        )

        if initiative is None:
            return {
                "selected_initiative": None,
                "status": "no_actionable_initiatives",
            }

        return {
            "selected_initiative": initiative,
        }

    def generate_tickets(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Generate the initial ticket batch."""
        initiative = state["selected_initiative"]

        if initiative is None:
            raise ValueError("No initiative selected.")

        batch = self.ticket_generator.generate(
            snapshot=state["snapshot"],
            analysis=state["analysis"],
            roadmap=state["roadmap"],
            initiative=initiative,
            completed_ids=state["completed_ids"],
        )

        return {"ticket_batch": batch}

    def evaluate_tickets(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Evaluate the current ticket batch."""
        initiative = state["selected_initiative"]

        if initiative is None:
            raise ValueError("No initiative selected.")

        evaluation = self.evaluator.evaluate(
            snapshot=state["snapshot"],
            analysis=state["analysis"],
            roadmap=state["roadmap"],
            initiative=initiative,
            batch=state["ticket_batch"],
            completed_ids=state["completed_ids"],
        )

        return {"evaluation": evaluation}

    def revise_tickets(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Revise tickets using previous evaluation feedback."""
        initiative = state["selected_initiative"]

        if initiative is None:
            raise ValueError("No initiative selected.")

        if state["revision_count"] >= state["max_revisions"]:
            raise ValueError("Revision limit reached.")

        batch = self.ticket_generator.generate(
            snapshot=state["snapshot"],
            analysis=state["analysis"],
            roadmap=state["roadmap"],
            initiative=initiative,
            completed_ids=state["completed_ids"],
            previous_batch=state["ticket_batch"],
            evaluation=state["evaluation"],
        )

        return {
            "ticket_batch": batch,
            "revision_count": state["revision_count"] + 1,
        }

    def finalize(
        self,
        state: WorkflowState,
    ) -> dict[str, Any]:
        """Determine the final workflow status."""
        if state["selected_initiative"] is None:
            return {
                "status": "no_actionable_initiatives",
            }

        if state["evaluation"].passed:
            return {
                "status": "ready_for_review",
            }

        if state["revision_count"] >= state["max_revisions"]:
            return {
                "status": "revision_limit_reached",
            }

        raise ValueError(
            "Cannot finalize workflow before evaluation passes or revision limit is reached."
        )
