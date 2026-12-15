"""Tests for scoped modernization conditional routing."""

import pytest

from architera.workflow.routing import (
    route_after_batch_evaluation,
    route_after_decomposition,
    route_after_individual_evaluation,
    route_after_plan,
    route_after_revision_scheduling,
    route_after_scope,
    route_after_ticket_selection,
)
from test_scoped_evaluation import make_evaluation, make_issue
from test_scoped_workflow_nodes import make_batch_evaluation
from test_ticket_refiner import make_investigation


@pytest.fixture
def state():
    return {
        "status": "running",
        "current_ticket_id": "T01",
        "pending_ticket_ids": ["T02"],
        "investigations": {},
        "individual_evaluations": {},
        "revision_actions": {},
        "revision_count": 0,
        "max_revisions": 2,
    }


class TestPlanningRouting:
    def test_continues_after_scope(self, state):
        assert route_after_scope(state) == "generate_plan"

    def test_stops_on_unresolved_scope(self, state):
        state["status"] = "unresolved_scope"

        assert route_after_scope(state) == "finalize"

    def test_continues_after_plan(self, state):
        assert route_after_plan(state) == "decompose_tickets"

    def test_stops_on_empty_plan(self, state):
        state["status"] = "no_actionable_changes"

        assert route_after_plan(state) == "finalize"

    def test_continues_after_decomposition(self, state):
        assert route_after_decomposition(state) == "select_ticket"

    def test_stops_without_source_permission(self, state):
        state["status"] = "source_access_required"

        assert route_after_decomposition(state) == "finalize"


class TestTicketSelectionRouting:
    def test_initial_ticket_requires_investigation(self, state):
        assert route_after_ticket_selection(state) == "investigate_ticket"

    def test_refinement_reuses_existing_investigation(self, state):
        state["revision_actions"] = {"T01": "revise_ticket"}

        state["investigations"] = {"T01": make_investigation()}

        assert route_after_ticket_selection(state) == "refine_ticket"

    def test_refinement_without_evidence_requires_investigation(self, state):
        state["revision_actions"] = {"T01": "revise_ticket"}

        assert route_after_ticket_selection(state) == "investigate_ticket"

    def test_reinvestigation_does_not_skip_investigation(self, state):
        state["revision_actions"] = {"T01": "reinvestigate"}

        state["investigations"] = {"T01": make_investigation()}

        assert route_after_ticket_selection(state) == "investigate_ticket"

    def test_empty_queue_routes_to_batch_evaluation(self, state):
        state["current_ticket_id"] = None
        state["pending_ticket_ids"] = []

        assert route_after_ticket_selection(state) == "evaluate_batch"

    def test_revision_limit_routes_to_finalize(self, state):
        state["status"] = "revision_limit_reached"
        state["current_ticket_id"] = None

        assert route_after_ticket_selection(state) == "finalize"


class TestIndividualEvaluationRouting:
    def test_passing_ticket_advances_queue(self, state):
        state["individual_evaluations"] = {"T01": make_evaluation()}

        assert route_after_individual_evaluation(state) == "select_ticket"

    def test_failed_ticket_schedules_revision(self, state):
        state["individual_evaluations"] = {"T01": make_evaluation(issues=[make_issue()])}

        assert route_after_individual_evaluation(state) == "schedule_revision"

    def test_failed_evaluation_reaches_scheduler_at_budget_limit(self, state):
        state["revision_count"] = 2

        state["individual_evaluations"] = {"T01": make_evaluation(issues=[make_issue()])}

        assert route_after_individual_evaluation(state) == "schedule_revision"

    def test_missing_current_ticket_is_invalid(self, state):
        state["current_ticket_id"] = None

        with pytest.raises(
            ValueError,
            match="without a selected ticket",
        ):
            route_after_individual_evaluation(state)


class TestBatchEvaluationRouting:
    def test_passing_batch_finalizes(self, state):
        state["batch_evaluation"] = make_batch_evaluation()

        assert route_after_batch_evaluation(state) == "finalize"

    def test_failed_batch_schedules_revision(self, state):
        state["batch_evaluation"] = make_batch_evaluation(
            issues=[make_issue(action="revise_ticket")]
        )

        assert route_after_batch_evaluation(state) == "schedule_revision"

    def test_missing_batch_evaluation_is_invalid(self, state):
        with pytest.raises(
            ValueError,
            match="Batch evaluation result is missing",
        ):
            route_after_batch_evaluation(state)


class TestRevisionSchedulingRouting:
    def test_continues_with_pending_revisions(self, state):
        assert route_after_revision_scheduling(state) == "select_ticket"

    @pytest.mark.parametrize(
        "status",
        [
            "human_review_required",
            "revision_limit_reached",
        ],
    )
    def test_terminal_status_finalizes(self, state, status):
        state["status"] = status

        assert route_after_revision_scheduling(state) == "finalize"

    def test_empty_revision_queue_returns_to_selection(self, state):
        state["pending_ticket_ids"] = []

        assert route_after_revision_scheduling(state) == "select_ticket"
