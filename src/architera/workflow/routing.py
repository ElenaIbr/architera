"""Conditional routing for modernization workflows."""

from typing import Literal

from architera.workflow.state import ScopedWorkflowState


def route_after_scope(
    state: ScopedWorkflowState,
) -> Literal["generate_plan", "finalize"]:
    """Continue only when modernization scope is available."""
    if state["status"] != "running":
        return "finalize"

    return "generate_plan"


def route_after_plan(
    state: ScopedWorkflowState,
) -> Literal["decompose_tickets", "finalize"]:
    """Continue only when actionable changes exist."""
    if state["status"] != "running":
        return "finalize"

    return "decompose_tickets"


def route_after_decomposition(
    state: ScopedWorkflowState,
) -> Literal["select_ticket", "finalize"]:
    """Start ticket processing when source access is permitted."""
    if state["status"] != "running":
        return "finalize"

    return "select_ticket"


def route_after_ticket_selection(
    state: ScopedWorkflowState,
) -> Literal[
    "investigate_ticket",
    "refine_ticket",
    "evaluate_batch",
    "finalize",
]:
    """Select the appropriate processing stage for the current ticket."""
    if state["status"] != "running":
        return "finalize"

    ticket_id = state["current_ticket_id"]

    if ticket_id is None:
        return "evaluate_batch"

    revision_action = state["revision_actions"].get(ticket_id)

    if revision_action == "revise_ticket" and ticket_id in state["investigations"]:
        return "refine_ticket"

    return "investigate_ticket"


def route_after_individual_evaluation(
    state: ScopedWorkflowState,
) -> Literal[
    "select_ticket",
    "schedule_revision",
    "finalize",
]:
    """Continue processing or schedule targeted corrections."""
    if state["status"] != "running":
        return "finalize"

    ticket_id = state["current_ticket_id"]

    if ticket_id is None:
        raise ValueError("Cannot route evaluation without a selected ticket.")

    evaluation = state["individual_evaluations"][ticket_id]

    if evaluation.passed:
        return "select_ticket"

    return "schedule_revision"


def route_after_batch_evaluation(
    state: ScopedWorkflowState,
) -> Literal["schedule_revision", "finalize"]:
    """Finalize a passing batch or schedule targeted revisions."""
    if state["status"] != "running":
        return "finalize"

    evaluation = state.get("batch_evaluation")

    if evaluation is None:
        raise ValueError("Batch evaluation result is missing.")

    if not any(issue.severity == "error" for issue in evaluation.issues):
        return "finalize"

    return "schedule_revision"


def route_after_revision_scheduling(
    state: ScopedWorkflowState,
) -> Literal["select_ticket", "finalize"]:
    """Continue only when automatic revision remains possible."""
    if state["status"] != "running":
        return "finalize"

    # An empty queue advances through selection to batch evaluation.
    return "select_ticket"
