"""Conditional routing for the modernization workflow."""

from typing import Literal

from architera.workflow.state import WorkflowState


def route_after_selection(
    state: WorkflowState,
) -> Literal["generate_tickets", "finalize"]:
    """Determine whether an actionable initiative is available."""
    if state["selected_initiative"] is None:
        return "finalize"

    return "generate_tickets"


def route_after_evaluation(
    state: WorkflowState,
) -> Literal["revise_tickets", "finalize"]:
    """Determine whether tickets require another revision."""
    if state["evaluation"].passed:
        return "finalize"

    if state["revision_count"] >= state["max_revisions"]:
        return "finalize"

    return "revise_tickets"
