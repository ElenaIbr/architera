"""Tests for scoped modernization workflow nodes."""

from unittest.mock import Mock

import pytest

from architera.models.evaluation.scoped import BatchEvaluationResult
from architera.models.planning.request import ModernizationRequest
from architera.workflow.nodes import ScopedWorkflowNodes, StrategicWorkflowNodes
from architera.workflow.progress import progress
from architera.workflow.state import StrategicWorkflowState
from test_codebase_tools import make_snapshot, write_file
from test_draft_ticket_models import make_batch
from test_investigation import SOURCE_FILE, make_ticket
from test_plan_validator import (
    make_change,
    make_component,
    make_plan,
    make_scope,
)
from test_scoped_evaluation import (
    make_evaluation,
    make_issue,
    make_refined,
    make_refined_batch,
)
from test_ticket_refiner import make_investigation


@pytest.fixture
def nodes():
    return ScopedWorkflowNodes(
        scope_resolver=Mock(),
        planner=Mock(),
        decomposer=Mock(),
        investigator=Mock(),
        refiner=Mock(),
        individual_evaluator=Mock(),
        batch_evaluator=Mock(),
    )


@pytest.fixture
def state(tmp_path):
    write_file(
        tmp_path,
        SOURCE_FILE,
        "class Screen\nval state = ScreenState()\n",
    )

    return {
        "snapshot": make_snapshot(SOURCE_FILE),
        "repository_root": tmp_path,
        "request": ModernizationRequest(),
        "allow_source_access": True,
        "allow_structural_summary": False,
        "scope": make_scope(
            primary_scope=[make_component(SOURCE_FILE)],
            supporting_scope=[],
        ),
        "plan": make_plan(
            changes=[make_change(target_components=[SOURCE_FILE], initiative_ids=[])]
        ),
        "draft_batch": make_batch(
            tickets=[make_ticket().model_copy(update={"initiative_ids": []})]
        ),
        "investigations": {},
        "refined_tickets": {},
        "individual_evaluations": {},
        "pending_ticket_ids": ["T01"],
        "current_ticket_id": None,
        "revision_feedback": {},
        "revision_actions": {},
        "max_revisions": 2,
        "revision_count": 0,
        "status": "running",
        "termination_reason": None,
    }


def select_current(nodes, state):
    state.update(nodes.select_ticket(state))


def make_batch_evaluation(**overrides):
    data = {
        "summary": "Batch evaluation completed.",
        "ticket_evaluations": [make_evaluation()],
        "issues": [],
        "strengths": [],
        "limitations": [],
        "semantic_evaluated": True,
    }

    data.update(overrides)

    return BatchEvaluationResult(**data)


@pytest.fixture
def strategic_nodes():
    return StrategicWorkflowNodes(analyzer=Mock(), roadmap_generator=Mock())


@pytest.mark.parametrize("allow_summary", [False, True])
def test_shared_progress_with_strategic_state(
    strategic_nodes, snapshot, analysis, roadmap, caplog, allow_summary
):
    state: StrategicWorkflowState = {
        "snapshot": snapshot,
        "allow_structural_summary": allow_summary,
    }
    strategic_nodes.analyzer.analyze.return_value = analysis
    strategic_nodes.roadmap_generator.generate.return_value = roadmap
    caplog.set_level("INFO", logger="architera.workflow.progress")

    update = progress(strategic_nodes.analyze)(state)
    assert update == {"analysis": analysis}
    strategic_nodes.analyzer.analyze.assert_called_once_with(
        snapshot, allow_structural_summary=allow_summary
    )
    assert progress(strategic_nodes.generate_roadmap)({**state, **update}) == {"roadmap": roadmap}
    strategic_nodes.roadmap_generator.generate.assert_called_once_with(
        snapshot=snapshot, analysis=analysis
    )
    for name in ("analyze", "generate_roadmap"):
        assert f"stage={name} event=start" in caplog.text
        assert f"stage={name} event=complete" in caplog.text
    assert "ticket_id" not in caplog.text


class TestStrategicNodes:
    def test_analyze(self, strategic_nodes, snapshot):
        result = strategic_nodes.analyze({"snapshot": snapshot, "allow_structural_summary": False})

        strategic_nodes.analyzer.analyze.assert_called_once_with(
            snapshot, allow_structural_summary=False
        )

        assert result["analysis"] == (strategic_nodes.analyzer.analyze.return_value)

    def test_generate_roadmap(self, strategic_nodes, snapshot, analysis):
        result = strategic_nodes.generate_roadmap(
            {"snapshot": snapshot, "analysis": analysis, "allow_structural_summary": False}
        )

        strategic_nodes.roadmap_generator.generate.assert_called_once_with(
            snapshot=snapshot,
            analysis=analysis,
        )

        assert result["roadmap"] == (strategic_nodes.roadmap_generator.generate.return_value)


class TestPlanningNodes:
    def test_resolves_scope(self, nodes, state):
        nodes.scope_resolver.resolve.return_value = state["scope"]

        result = nodes.resolve_scope(state)

        assert result["scope"] == state["scope"]

    def test_stops_on_unresolved_scope(self, nodes, state):
        nodes.scope_resolver.resolve.return_value = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient information."],
        )

        result = nodes.resolve_scope(state)

        assert result["status"] == "unresolved_scope"

    def test_generates_plan(self, nodes, state):
        nodes.planner.generate.return_value = state["plan"]

        result = nodes.generate_plan(state)

        assert result["plan"] == state["plan"]

    def test_stops_on_empty_plan(self, nodes, state):
        nodes.planner.generate.return_value = make_plan(
            changes=[],
            success_criteria=[],
        )

        result = nodes.generate_plan(state)

        assert result["status"] == "no_actionable_changes"

    def test_decomposes_tickets(self, nodes, state):
        nodes.decomposer.decompose.return_value = state["draft_batch"]

        result = nodes.decompose_tickets(state)

        assert result["draft_batch"] == state["draft_batch"]
        assert result["pending_ticket_ids"] == ["T01"]

    def test_requires_source_permission(self, nodes, state):
        state["allow_source_access"] = False

        nodes.decomposer.decompose.return_value = state["draft_batch"]

        result = nodes.decompose_tickets(state)

        assert result["status"] == "source_access_required"

        nodes.investigator.investigate.assert_not_called()

    def test_orders_tickets_by_dependencies(self, nodes, state):
        first = make_ticket()

        second = make_ticket().model_copy(
            update={
                "id": "T02",
                "dependencies": ["T01"],
            }
        )

        nodes.decomposer.decompose.return_value = make_batch(tickets=[second, first])

        result = nodes.decompose_tickets(state)

        assert result["pending_ticket_ids"] == ["T01", "T02"]


class TestTicketProcessingNodes:
    def test_selects_ticket(self, nodes, state):
        result = nodes.select_ticket(state)

        assert result["current_ticket_id"] == "T01"
        assert result["pending_ticket_ids"] == []
        assert result["revision_count"] == 0

        assert state["pending_ticket_ids"] == ["T01"]

    def test_empty_queue_clears_current_ticket(self, nodes, state):
        state["pending_ticket_ids"] = []
        state["current_ticket_id"] = "T01"

        result = nodes.select_ticket(state)

        assert result["current_ticket_id"] is None

    def test_revision_consumes_budget(self, nodes, state):
        state["revision_actions"] = {"T01": "revise_ticket"}

        result = nodes.select_ticket(state)

        assert result["revision_count"] == 1

    def test_revision_limit_stops_selection(self, nodes, state):
        state["revision_count"] = 2
        state["revision_actions"] = {"T01": "reinvestigate"}

        result = nodes.select_ticket(state)

        assert result["status"] == "revision_limit_reached"
        assert result["current_ticket_id"] is None

    def test_selection_invalidates_stale_evaluations(self, nodes, state):
        state["individual_evaluations"] = {
            "T01": make_evaluation(),
            "T02": make_evaluation(ticket_id="T02"),
        }

        state["batch_evaluation"] = make_batch_evaluation()

        result = nodes.select_ticket(state)

        assert "T01" not in result["individual_evaluations"]
        assert "T02" in result["individual_evaluations"]
        assert result["batch_evaluation"] is None
        assert result["refined_batch"] is None

        assert "T01" in state["individual_evaluations"]

    def test_investigates_with_restricted_codebase(self, nodes, state):
        select_current(nodes, state)

        investigation = make_investigation()

        nodes.investigator.investigate.return_value = investigation

        result = nodes.investigate_ticket(state)

        assert result["investigations"]["T01"] == investigation

        kwargs = nodes.investigator.investigate.call_args.kwargs

        codebase = kwargs["codebase"]

        assert codebase.access.policy.allow_source_access
        assert codebase.access.policy.allowed_components == (SOURCE_FILE,)

        assert codebase.list_files().paths == [SOURCE_FILE]

    def test_investigation_rejects_disabled_source_access(self, nodes, state):
        select_current(nodes, state)
        state["allow_source_access"] = False

        with pytest.raises(
            ValueError,
            match="Source access",
        ):
            nodes.investigate_ticket(state)

        nodes.investigator.investigate.assert_not_called()

    def test_passes_previous_investigation_and_feedback(self, nodes, state):
        select_current(nodes, state)

        previous = make_investigation()
        feedback = [make_issue()]

        state["investigations"] = {"T01": previous}
        state["revision_feedback"] = {"T01": feedback}

        nodes.investigator.investigate.return_value = make_investigation()

        nodes.investigate_ticket(state)

        kwargs = nodes.investigator.investigate.call_args.kwargs

        assert kwargs["previous_investigation"] == previous
        assert kwargs["feedback"] == feedback

    def test_refines_selected_ticket(self, nodes, state):
        select_current(nodes, state)

        state["investigations"] = {"T01": make_investigation()}

        refined = make_refined()

        nodes.refiner.refine.return_value = refined

        result = nodes.refine_ticket(state)

        assert result["refined_tickets"]["T01"] == refined

        kwargs = nodes.refiner.refine.call_args.kwargs

        assert kwargs["investigation"] == (state["investigations"]["T01"])

    def test_passes_refinement_feedback(self, nodes, state):
        select_current(nodes, state)

        previous = make_refined()
        feedback = [make_issue(action="revise_ticket")]

        state["investigations"] = {"T01": make_investigation()}

        state["refined_tickets"] = {"T01": previous}

        state["revision_feedback"] = {"T01": feedback}

        nodes.refiner.refine.return_value = make_refined()

        nodes.refine_ticket(state)

        kwargs = nodes.refiner.refine.call_args.kwargs

        assert kwargs["previous_ticket"] == previous
        assert kwargs["feedback"] == feedback

    def test_evaluates_latest_ticket(self, nodes, state):
        select_current(nodes, state)

        state["investigations"] = {"T01": make_investigation()}

        state["refined_tickets"] = {"T01": make_refined()}

        state["revision_actions"] = {"T01": "revise_ticket"}

        state["revision_feedback"] = {"T01": [make_issue()]}

        nodes.individual_evaluator.evaluate.return_value = make_evaluation()

        result = nodes.evaluate_ticket(state)

        assert result["individual_evaluations"]["T01"].passed
        assert result["revision_actions"] == {}
        assert result["revision_feedback"] == {}


class TestRevisionScheduling:
    def test_schedules_refinement(self, nodes, state):
        select_current(nodes, state)

        state["individual_evaluations"] = {
            "T01": make_evaluation(issues=[make_issue(action="revise_ticket")])
        }

        result = nodes.schedule_revision(state)

        assert result["pending_ticket_ids"] == ["T01"]

        assert result["revision_actions"] == {"T01": "revise_ticket"}

    def test_prioritizes_reinvestigation(self, nodes, state):
        select_current(nodes, state)

        state["individual_evaluations"] = {
            "T01": make_evaluation(
                issues=[
                    make_issue(action="revise_ticket"),
                    make_issue(action="reinvestigate"),
                ]
            )
        }

        result = nodes.schedule_revision(state)

        assert result["revision_actions"] == {"T01": "reinvestigate"}

    def test_human_review_has_highest_priority(self, nodes, state):
        select_current(nodes, state)

        state["individual_evaluations"] = {
            "T01": make_evaluation(
                issues=[
                    make_issue(action="reinvestigate"),
                    make_issue(action="human_review"),
                ]
            )
        }

        result = nodes.schedule_revision(state)

        assert "engineering decision" in result["termination_reason"]
        assert "revision_actions" not in result

    def test_respects_global_revision_budget(self, nodes, state):
        select_current(nodes, state)

        state["revision_count"] = state["max_revisions"]

        state["individual_evaluations"] = {"T01": make_evaluation(issues=[make_issue()])}

        result = nodes.schedule_revision(state)

        assert "exhausted" in result["termination_reason"]
        assert "revision_actions" not in result

    def test_schedules_only_affected_batch_tickets(self, nodes, state):
        second = make_ticket().model_copy(update={"id": "T02"})

        state["draft_batch"] = make_batch(tickets=[make_ticket(), second])

        state["pending_ticket_ids"] = []
        state["current_ticket_id"] = None

        state["batch_evaluation"] = make_batch_evaluation(
            issues=[
                make_issue(
                    ticket_ids=["T02"],
                    action="revise_ticket",
                )
            ]
        )

        result = nodes.schedule_revision(state)

        assert result["pending_ticket_ids"] == ["T02"]

        assert result["revision_actions"] == {"T02": "revise_ticket"}


class TestBatchNodes:
    def test_evaluates_complete_batch(self, nodes, state):
        state["pending_ticket_ids"] = []

        state["refined_tickets"] = {"T01": make_refined()}

        state["individual_evaluations"] = {"T01": make_evaluation()}

        nodes.batch_evaluator.evaluate.return_value = make_batch_evaluation()

        result = nodes.evaluate_batch(state)

        assert result["refined_batch"].ticket_count == 1
        assert result["batch_evaluation"].passed

    def test_rejects_unprocessed_tickets(self, nodes, state):
        with pytest.raises(
            ValueError,
            match="unprocessed tickets",
        ):
            nodes.evaluate_batch(state)

        nodes.batch_evaluator.evaluate.assert_not_called()

    def test_finalizes_passing_batch(self, nodes, state):
        state["pending_ticket_ids"] = []
        state["refined_batch"] = make_refined_batch()
        state["batch_evaluation"] = make_batch_evaluation()

        result = nodes.finalize(state)

        assert result["status"] == "ready_for_review"

    def test_preserves_terminal_status(self, nodes, state):
        state["status"] = "unresolved_scope"

        assert nodes.finalize(state) == {}

    def test_does_not_finalize_without_evaluation(self, nodes, state):
        result = nodes.finalize(state)

        assert result["status"] == "human_review_required"


@pytest.mark.parametrize("supporting", [True, False])
def test_supporting_files_require_both_permissions(nodes, state, supporting):
    select_current(nodes, state)
    related = "config/settings.gradle"
    state["snapshot"] = make_snapshot(SOURCE_FILE, related, "unrelated.kt", "private/.env")
    state["scope"].supporting_scope = [make_component(related)]
    state["request"] = ModernizationRequest(allow_supporting_changes=supporting)
    nodes.investigator.investigate.return_value = make_investigation()
    nodes.investigate_ticket(state)
    tools = nodes.investigator.investigate.call_args.kwargs["codebase"]
    assert set(tools.list_files().paths) == (
        {SOURCE_FILE, related} if supporting else {SOURCE_FILE}
    )
    state["allow_source_access"] = False
    with pytest.raises(ValueError, match="Source access"):
        nodes.investigate_ticket(state)
    nodes.investigator.investigate.assert_called_once()


def test_read_only_investigation_with_supporting_changes_disabled(nodes, state):
    select_current(nodes, state)
    related = "shared/Contract.kt"
    state["snapshot"] = make_snapshot(SOURCE_FILE, related, "unrelated.kt")
    state["request"] = ModernizationRequest(allow_supporting_changes=False)
    state["scope"].investigation_files = [related]
    nodes.investigator.investigate.return_value = make_investigation()
    nodes.investigate_ticket(state)
    tools = nodes.investigator.investigate.call_args.kwargs["codebase"]
    assert set(tools.list_files().paths) == {SOURCE_FILE, related}
    state["allow_source_access"] = False
    with pytest.raises(ValueError, match="Source access"):
        nodes.investigate_ticket(state)
