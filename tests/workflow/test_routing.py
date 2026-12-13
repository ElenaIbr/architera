"""Workflow routing without an LLM."""

from architera.models.evaluation.result import EvaluationIssue
from architera.workflow.routing import route_after_evaluation, route_after_selection


def test_selection(workflow_state):
    assert route_after_selection(workflow_state) == "generate_tickets"
    workflow_state["selected_initiative"] = None
    assert route_after_selection(workflow_state) == "finalize"


def test_passed_evaluation(workflow_state):
    assert route_after_evaluation(workflow_state) == "finalize"


def test_failed_evaluation(workflow_state):
    workflow_state["evaluation"].issues.append(
        EvaluationIssue(
            ticket_id=None,
            source="semantic",
            category="quality",
            severity="error",
            description="Invalid",
            recommendation="Fix",
            evidence=[],
        )
    )
    assert route_after_evaluation(workflow_state) == "revise_tickets"
    workflow_state["revision_count"] = workflow_state["max_revisions"]
    assert route_after_evaluation(workflow_state) == "finalize"
