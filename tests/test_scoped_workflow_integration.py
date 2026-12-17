"""Integration tests for the compiled scoped modernization graph."""

from unittest.mock import Mock

import pytest

from architera.workflow.graph import (
    ScopedModernizationWorkflow,
    build_scoped_workflow,
)
from test_draft_ticket_models import make_batch
from test_investigation import make_ticket
from test_plan_validator import make_plan, make_scope
from test_scoped_evaluation import (
    make_evaluation,
    make_issue,
    make_refined,
)
from test_scoped_workflow_nodes import (
    make_batch_evaluation,
)
from test_scoped_workflow_nodes import nodes as nodes
from test_scoped_workflow_nodes import state as state
from test_ticket_refiner import make_investigation, make_specification


@pytest.fixture
def workflow(nodes, state):
    """Build a real LangGraph with mocked domain components."""

    nodes.scope_resolver.resolve.return_value = state["scope"]

    nodes.planner.generate.return_value = state["plan"]

    nodes.decomposer.decompose.return_value = state["draft_batch"]

    def investigate(**kwargs):
        return make_investigation(ticket_id=kwargs["ticket"].id)

    def refine(**kwargs):
        return make_refined(ticket=kwargs["ticket"])

    def evaluate(**kwargs):
        return make_evaluation(ticket_id=kwargs["draft"].id)

    def evaluate_batch(**kwargs):
        return make_batch_evaluation(ticket_evaluations=kwargs["ticket_evaluations"])

    nodes.investigator.investigate.side_effect = investigate
    nodes.refiner.refine.side_effect = refine
    nodes.individual_evaluator.evaluate.side_effect = evaluate

    nodes.batch_evaluator.evaluate.side_effect = evaluate_batch

    # Bypass provider initialization while preserving the real
    # workflow.run() and compiled LangGraph implementation.
    instance = ScopedModernizationWorkflow.__new__(ScopedModernizationWorkflow)

    instance.llm = Mock()
    instance.nodes = nodes
    instance.graph = build_scoped_workflow(nodes)

    return instance


def run_workflow(workflow, state, **overrides):
    """Execute the actual workflow entry point."""
    options = {
        "snapshot": state["snapshot"],
        "repository_root": state["repository_root"],
        "request": state["request"],
        "allow_source_access": True,
        "max_revisions": 2,
    }

    options.update(overrides)

    return workflow.run(**options)


class TestHappyPath:
    def test_completes_entire_workflow(self, workflow, nodes, state):
        result = run_workflow(workflow, state)

        assert result["status"] == "ready_for_review"
        assert result["revision_count"] == 0
        assert result["pending_ticket_ids"] == []
        assert result["current_ticket_id"] is None

        assert "analysis" not in result and "roadmap" not in result
        for component in (
            nodes.scope_resolver.resolve,
            nodes.planner.generate,
            nodes.decomposer.decompose,
        ):
            assert component.call_args.kwargs["analysis"] is None
            assert component.call_args.kwargs["roadmap"] is None
        assert nodes.batch_evaluator.evaluate.call_args.kwargs["roadmap"] is None
        assert result["scope"] == state["scope"]
        assert result["plan"] == state["plan"]

        assert set(result["investigations"]) == {"T01"}
        assert set(result["refined_tickets"]) == {"T01"}
        assert set(result["individual_evaluations"]) == {"T01"}

        assert result["refined_batch"].ticket_count == 1
        assert result["batch_evaluation"].passed
        assert result["revision_history"] == []

        nodes.scope_resolver.resolve.assert_called_once()
        nodes.planner.generate.assert_called_once()
        nodes.decomposer.decompose.assert_called_once()
        nodes.investigator.investigate.assert_called_once()
        nodes.refiner.refine.assert_called_once()
        nodes.individual_evaluator.evaluate.assert_called_once()
        nodes.batch_evaluator.evaluate.assert_called_once()

    def test_executes_components_in_expected_order(self, workflow, nodes, state):
        tracker = Mock()

        tracker.attach_mock(nodes.scope_resolver.resolve, "scope")

        tracker.attach_mock(nodes.planner.generate, "plan")

        tracker.attach_mock(nodes.decomposer.decompose, "decompose")

        tracker.attach_mock(nodes.investigator.investigate, "investigate")

        tracker.attach_mock(nodes.refiner.refine, "refine")

        tracker.attach_mock(nodes.individual_evaluator.evaluate, "evaluate")

        tracker.attach_mock(nodes.batch_evaluator.evaluate, "batch")

        run_workflow(workflow, state)

        actual_order = [entry[0] for entry in tracker.mock_calls]

        assert actual_order == [
            "scope",
            "plan",
            "decompose",
            "investigate",
            "refine",
            "evaluate",
            "batch",
        ]


class TestEarlyTermination:
    def test_unresolved_scope_stops_planning(self, workflow, nodes, state):
        nodes.scope_resolver.resolve.return_value = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Unable to resolve requested scope."],
        )

        result = run_workflow(workflow, state)

        assert result["status"] == "unresolved_scope"
        assert result["termination_reason"]

        nodes.planner.generate.assert_not_called()
        nodes.decomposer.decompose.assert_not_called()
        nodes.investigator.investigate.assert_not_called()
        nodes.batch_evaluator.evaluate.assert_not_called()

    def test_empty_plan_stops_decomposition(self, workflow, nodes, state):
        nodes.planner.generate.return_value = make_plan(
            changes=[],
            success_criteria=[],
        )

        result = run_workflow(workflow, state)

        assert result["status"] == "no_actionable_changes"

        nodes.decomposer.decompose.assert_not_called()
        nodes.investigator.investigate.assert_not_called()
        nodes.batch_evaluator.evaluate.assert_not_called()

    def test_disabled_source_access_stops_investigation(self, workflow, nodes, state):
        result = run_workflow(
            workflow,
            state,
            allow_source_access=False,
        )

        assert result["status"] == "source_access_required"
        assert "draft_batch" in result
        assert result["investigations"] == {}
        assert result["refined_tickets"] == {}

        nodes.investigator.investigate.assert_not_called()
        nodes.refiner.refine.assert_not_called()
        nodes.individual_evaluator.evaluate.assert_not_called()
        nodes.batch_evaluator.evaluate.assert_not_called()


class TestIndividualRevision:
    def test_refinement_revision_reuses_investigation(self, workflow, nodes, state):
        issue = make_issue(
            action="revise_ticket",
            description="Improve acceptance criteria.",
        )

        nodes.individual_evaluator.evaluate.side_effect = [
            make_evaluation(issues=[issue]),
            make_evaluation(),
        ]

        result = run_workflow(workflow, state)

        assert result["status"] == "ready_for_review"
        assert result["revision_count"] == 1

        nodes.investigator.investigate.assert_called_once()

        assert nodes.refiner.refine.call_count == 2

        assert nodes.individual_evaluator.evaluate.call_count == 2

        revision_call = nodes.refiner.refine.call_args_list[1].kwargs

        assert revision_call["feedback"] == [issue]

        assert revision_call["previous_ticket"] is not None

        assert result["revision_actions"] == {}
        assert result["revision_feedback"] == {}

        nodes.scope_resolver.resolve.assert_called_once()
        nodes.planner.generate.assert_called_once()
        nodes.decomposer.decompose.assert_called_once()

    def test_reinvestigation_refreshes_evidence(self, workflow, nodes, state):
        issue = make_issue(
            action="reinvestigate",
            description="Collect additional source evidence.",
        )

        nodes.individual_evaluator.evaluate.side_effect = [
            make_evaluation(issues=[issue]),
            make_evaluation(),
        ]

        result = run_workflow(workflow, state)

        assert result["status"] == "ready_for_review"
        assert result["revision_count"] == 1

        assert nodes.investigator.investigate.call_count == 2
        assert nodes.refiner.refine.call_count == 2

        second_investigation = nodes.investigator.investigate.call_args_list[1].kwargs

        assert second_investigation["feedback"] == [issue]

        assert second_investigation["previous_investigation"] is not None

        nodes.scope_resolver.resolve.assert_called_once()
        nodes.planner.generate.assert_called_once()

    def test_exhausted_revision_budget_stops_workflow(self, workflow, nodes, state):
        issue = make_issue(action="revise_ticket")

        nodes.individual_evaluator.evaluate.side_effect = None

        nodes.individual_evaluator.evaluate.return_value = make_evaluation(issues=[issue])

        result = run_workflow(
            workflow,
            state,
            max_revisions=2,
        )

        assert result["status"] == "revision_limit_reached"
        assert result["revision_count"] == 2

        assert nodes.refiner.refine.call_count == 3

        assert nodes.individual_evaluator.evaluate.call_count == 3

        nodes.investigator.investigate.assert_called_once()
        nodes.batch_evaluator.evaluate.assert_called_once()
        assert not result["batch_evaluation"].passed

    def test_zero_revision_budget_prevents_retry(self, workflow, nodes, state):
        nodes.individual_evaluator.evaluate.side_effect = [make_evaluation(issues=[make_issue()])]

        result = run_workflow(
            workflow,
            state,
            max_revisions=0,
        )

        assert result["status"] == "revision_limit_reached"
        assert result["revision_count"] == 0

        nodes.investigator.investigate.assert_called_once()
        nodes.refiner.refine.assert_called_once()

    def test_human_review_stops_automatic_revision(self, workflow, nodes, state):
        nodes.individual_evaluator.evaluate.side_effect = [
            make_evaluation(
                issues=[
                    make_issue(action="reinvestigate"),
                    make_issue(action="human_review"),
                ]
            )
        ]

        result = run_workflow(workflow, state)

        assert result["status"] == "human_review_required"
        assert result["revision_count"] == 0

        nodes.investigator.investigate.assert_called_once()
        nodes.refiner.refine.assert_called_once()
        nodes.batch_evaluator.evaluate.assert_called_once()
        assert not result["batch_evaluation"].passed

    def test_failed_evaluation_without_feedback_stops(self, workflow, nodes, state):
        nodes.individual_evaluator.evaluate.side_effect = [
            make_evaluation(
                semantic_evaluated=False,
                issues=[],
            )
        ]

        result = run_workflow(workflow, state)

        assert result["status"] == "human_review_required"
        assert result["revision_count"] == 0


class TestBatchRevision:
    def configure_two_tickets(self, nodes):
        first = make_ticket()

        second = first.model_copy(
            update={
                "id": "T02",
                "dependencies": ["T01"],
            }
        )

        nodes.decomposer.decompose.return_value = make_batch(tickets=[second, first])

    def test_processes_tickets_in_dependency_order(self, workflow, nodes, state):
        self.configure_two_tickets(nodes)

        result = run_workflow(workflow, state)

        assert result["status"] == "ready_for_review"

        assert result["refined_batch"].ticket_count == 2

        calls = nodes.investigator.investigate.call_args_list

        assert [entry.kwargs["ticket"].id for entry in calls] == ["T01", "T02"]

    def test_revises_only_affected_ticket(self, workflow, nodes, state):
        self.configure_two_tickets(nodes)

        issue = make_issue(
            ticket_ids=["T02"],
            action="revise_ticket",
            description="Resolve conflicting acceptance criteria.",
        )

        def evaluate_batch(**kwargs):
            count = nodes.batch_evaluator.evaluate.call_count

            return make_batch_evaluation(
                ticket_evaluations=kwargs["ticket_evaluations"],
                issues=[issue] if count == 1 else [],
            )

        nodes.batch_evaluator.evaluate.side_effect = evaluate_batch

        result = run_workflow(workflow, state)

        assert result["status"] == "ready_for_review"
        assert result["revision_count"] == 1

        assert nodes.investigator.investigate.call_count == 2
        assert nodes.refiner.refine.call_count == 3

        assert nodes.individual_evaluator.evaluate.call_count == 3

        assert nodes.batch_evaluator.evaluate.call_count == 2

        refinement_ids = [
            entry.kwargs["ticket"].id for entry in nodes.refiner.refine.call_args_list
        ]

        assert refinement_ids == ["T01", "T02", "T02"]

        latest_revision = nodes.refiner.refine.call_args.kwargs

        assert latest_revision["feedback"] == [issue]

        assert result["batch_evaluation"].passed
        (record,) = result["revision_history"]
        assert record["triggered_by"] == "batch"
        assert record["previous_evaluation_passed"] is False
        assert record["batch_passed"] is True

        nodes.scope_resolver.resolve.assert_called_once()
        nodes.decomposer.decompose.assert_called_once()

    def test_batch_revision_refreshes_individual_evaluation(self, workflow, nodes, state):
        issue = make_issue(
            action="revise_ticket",
        )

        initial_evaluation = make_evaluation(summary="Initial evaluation.")

        revised_evaluation = make_evaluation(summary="Revised evaluation.")

        nodes.individual_evaluator.evaluate.side_effect = [
            initial_evaluation,
            revised_evaluation,
        ]

        nodes.batch_evaluator.evaluate.side_effect = [
            make_batch_evaluation(
                ticket_evaluations=[initial_evaluation],
                issues=[issue],
            ),
            make_batch_evaluation(
                ticket_evaluations=[revised_evaluation],
            ),
        ]

        result = run_workflow(workflow, state)

        assert result["status"] == "ready_for_review"

        second_batch_call = nodes.batch_evaluator.evaluate.call_args_list[1].kwargs

        assert second_batch_call["ticket_evaluations"] == [revised_evaluation]

        assert result["individual_evaluations"]["T01"] == (revised_evaluation)

    def test_batch_human_review_stops_workflow(self, workflow, nodes, state):
        nodes.batch_evaluator.evaluate.side_effect = [
            make_batch_evaluation(
                issues=[
                    make_issue(
                        ticket_ids=[],
                        action="human_review",
                    )
                ]
            )
        ]

        result = run_workflow(workflow, state)

        assert result["status"] == "human_review_required"
        assert result["revision_count"] == 0

        nodes.refiner.refine.assert_called_once()
        nodes.batch_evaluator.evaluate.assert_called_once()

    def test_batch_revision_budget_is_global(self, workflow, nodes, state):
        issue = make_issue(action="revise_ticket")

        # Consume the only revision during individual evaluation.
        nodes.individual_evaluator.evaluate.side_effect = [
            make_evaluation(issues=[issue]),
            make_evaluation(),
        ]

        # Batch evaluation requests another revision.
        nodes.batch_evaluator.evaluate.side_effect = [make_batch_evaluation(issues=[issue])]

        result = run_workflow(
            workflow,
            state,
            max_revisions=1,
        )

        assert result["status"] == "revision_limit_reached"
        assert result["revision_count"] == 1

        assert nodes.refiner.refine.call_count == 2
        nodes.batch_evaluator.evaluate.assert_called_once()


class TestWorkflowLifecycle:
    def test_runs_do_not_share_state(self, workflow, nodes, state):
        first = run_workflow(workflow, state)

        second = run_workflow(
            workflow,
            state,
            allow_source_access=False,
        )

        assert first["status"] == "ready_for_review"
        assert second["status"] == "source_access_required"

        assert first["investigations"]
        assert second["investigations"] == {}

        assert second["individual_evaluations"] == {}
        assert second["refined_tickets"] == {}
        assert second["revision_count"] == 0
        assert second["batch_evaluation"] is None

        assert nodes.scope_resolver.resolve.call_count == 2

    def test_rejects_negative_revision_budget(self, workflow, nodes, state):
        with pytest.raises(
            ValueError,
            match="non-negative",
        ):
            run_workflow(
                workflow,
                state,
                max_revisions=-1,
            )

        nodes.scope_resolver.resolve.assert_not_called()

    def test_rejects_file_as_repository_root(self, workflow, nodes, state):
        root_file = state["repository_root"] / "file.txt"
        root_file.write_text("Not a repository.")

        with pytest.raises(
            ValueError,
            match="must be a directory",
        ):
            run_workflow(
                workflow,
                state,
                repository_root=root_file,
            )

        nodes.scope_resolver.resolve.assert_not_called()


@pytest.mark.parametrize(
    ("description", "reason"),
    [
        ("Requires external documentation", "External"),
        ("Target version is unspecified", "target decision"),
        ("Wrapper is outside the permitted scope", "scope"),
    ],
)
def test_unavailable_evidence_stops_without_retry(workflow, nodes, state, description, reason):
    issue = make_issue(description=description, action="reinvestigate")
    nodes.individual_evaluator.evaluate.side_effect = [make_evaluation(issues=[issue])]
    result = run_workflow(workflow, state)
    assert result["status"] == "human_review_required"
    assert reason in result["termination_reason"]
    assert result["revision_count"] == 0
    nodes.investigator.investigate.assert_called_once()


def test_repeated_evidence_preserves_history_and_stops(workflow, nodes, state, caplog):
    import logging

    caplog.set_level(logging.DEBUG, logger="architera.workflow.progress")
    issue = make_issue(description="synthetic-secret", action="reinvestigate")
    nodes.individual_evaluator.evaluate.side_effect = [make_evaluation(issues=[issue])] * 2
    nodes.decomposer.decompose.return_value.tickets[
        0
    ].title = "https://synthetic-secret@example.org"
    result = run_workflow(workflow, state, max_revisions=5)
    assert result["status"] == "human_review_required"
    assert "no new evidence" in result["termination_reason"]
    assert nodes.investigator.investigate.call_count == 2
    (record,) = result["revision_history"]
    assert record["new_evidence"] is False
    assert record["evaluation_passed"] is False
    assert record["previous_evaluation_passed"] is False
    assert record["action"] == "reinvestigate"
    assert record["revision_number"] == 1
    assert record["ticket_id"] == "T01"
    assert "synthetic-secret" not in record["reason"]
    for field in (
        "stage=select_ticket",
        "model_calls=3",
        "tool_calls=1",
        "action=reinvestigate",
        "status=human_review_required",
        "duration=",
        "errors=1",
    ):
        assert field in caplog.text
    for private in ("synthetic-secret", "class Screen", "example.org"):
        assert private not in caplog.text


def test_history_on_exhaustion(workflow, nodes, state):
    issue = make_issue(action="revise_ticket")
    nodes.individual_evaluator.evaluate.side_effect = [make_evaluation(issues=[issue])] * 3
    result = run_workflow(workflow, state)
    assert result["status"] == "revision_limit_reached"
    assert [r["revision_number"] for r in result["revision_history"]] == [1, 2]
    assert all(r["evaluation_passed"] is False for r in result["revision_history"])


def test_new_source_evidence_keeps_retry_available(workflow, nodes, state):
    initial = make_investigation()
    more = make_investigation()
    more.evidence[0].end_line += 1
    nodes.investigator.investigate.side_effect = [initial, more, more]
    failure = make_evaluation(issues=[make_issue(action="reinvestigate")])
    nodes.individual_evaluator.evaluate.side_effect = [failure, failure, make_evaluation()]
    result = run_workflow(workflow, state)
    assert result["status"] == "ready_for_review"
    assert [r["new_evidence"] for r in result["revision_history"]] == [True, False]
    assert [r["evaluation_passed"] for r in result["revision_history"]] == [False, True]


def test_repeated_batch_investigation_stops_without_new_evidence(workflow, nodes, state):
    issue = make_issue(action="reinvestigate")
    nodes.batch_evaluator.evaluate.side_effect = [
        make_batch_evaluation(issues=[issue]),
        make_batch_evaluation(issues=[issue]),
    ]
    result = run_workflow(workflow, state)
    assert result["status"] == "human_review_required"
    assert result["revision_count"] == 1
    assert result["revision_history"][0]["batch_passed"] is False
    assert nodes.investigator.investigate.call_count == 2


@pytest.mark.parametrize(
    ("action", "budget", "status"),
    [
        ("human_review", 2, "human_review_required"),
        ("revise_ticket", 0, "revision_limit_reached"),
        ("revise_ticket", 1, "revision_limit_reached"),
    ],
)
def test_unresolved_ticket_preserves_independent_work_and_exports_dependencies(
    workflow, nodes, state, tmp_path, snapshot, action, budget, status
):
    import json

    from architera.export.scoped_exporter import ScopedReportExporter

    state["snapshot"] = snapshot
    first = make_ticket()
    second = first.model_copy(update={"id": "T02"})
    dependent = first.model_copy(update={"id": "T03", "dependencies": ["T01"]})
    nodes.decomposer.decompose.return_value = make_batch(tickets=[first, second, dependent])

    def evaluate(draft, **kwargs):
        return make_evaluation(
            ticket_id=draft.id, issues=[make_issue(action=action)] if draft.id == "T01" else []
        )

    nodes.individual_evaluator.evaluate.side_effect = evaluate
    result = run_workflow(workflow, state, max_revisions=budget)
    assert result["status"] == status
    assert (
        result["revision_count"]
        == len(result["revision_history"])
        == (0 if action == "human_review" else budget)
    )
    assert result["individual_evaluations"]["T01"].limitations
    assert len(result["batch_evaluation"].ticket_evaluations) == 3
    ScopedReportExporter().export(result, tmp_path)
    report = json.loads((tmp_path / "tickets.json").read_text())
    assert report["human_approval_required"] and not report["ready_for_review"]
    tickets = {item["draft"]["id"]: item for item in report["tickets"]}
    assert tickets["T01"]["review_status"] == "needs_review"
    assert tickets["T02"]["review_status"] == "ready_for_review"
    assert tickets["T03"]["review_status"] == "blocked"
    assert tickets["T03"]["blocked_by"] == ["T01"]


def test_invalid_refinement_does_not_discard_independent_ticket(workflow, nodes, state):
    from langchain_core.exceptions import OutputParserException

    from architera.evaluation.individual import IndividualTicketEvaluator

    first = make_ticket()
    second = first.model_copy(update={"id": "T02"})
    nodes.decomposer.decompose.return_value = make_batch(tickets=[first, second])
    nodes.refiner.refine.side_effect = [
        OutputParserException("invalid synthetic response"),
        make_refined(second),
    ]

    def evaluate(**kwargs):
        if kwargs["draft"].id == "T01":
            return IndividualTicketEvaluator(Mock()).evaluate(**kwargs)
        return make_evaluation(ticket_id="T02")

    nodes.individual_evaluator.evaluate.side_effect = evaluate
    result = run_workflow(workflow, state)
    assert result["status"] == "human_review_required"
    first_spec = result["refined_tickets"]["T01"].specification
    assert first_spec.status == "blocked" and first_spec.blockers
    assert not first_spec.implementation_steps
    assert "synthetic" not in first_spec.model_dump_json()
    assert result["individual_evaluations"]["T02"].passed
    assert result["refined_batch"].ticket_count == 2


@pytest.mark.parametrize("parser_failure", [False, True])
def test_blocked_reports_preserve_findings_and_safe_reasons(
    workflow, nodes, state, tmp_path, snapshot, parser_failure
):
    import json

    from langchain_core.exceptions import OutputParserException

    from architera.export.scoped_exporter import ScopedReportExporter
    from architera.ticket.refiner import TicketRefiner

    state["snapshot"] = snapshot
    model = Mock()
    nodes.refiner = TicketRefiner(llm=model)
    invoke = model.with_structured_output.return_value.invoke
    if parser_failure:
        invoke.side_effect = OutputParserException("private-response")
        reasons = ["Invalid structured ticket specification."]
    else:
        invoke.return_value = make_specification(
            affected_files=["../private-path"],
            evidence_ids=["private-id"],
            current_behavior="private-response",
        )
        reasons = [
            "Affected file is outside permitted scope.",
            "Affected file was not observed.",
            "Specification references unknown evidence.",
        ]

    result = run_workflow(workflow, state)
    assert invoke.call_count == 3
    ScopedReportExporter().export(result, tmp_path)
    report = json.loads((tmp_path / "tickets.json").read_text())
    ticket = report["tickets"][0]
    spec = ticket["specification"]
    assert ticket["review_status"] == spec["status"] == "blocked"
    assert not spec["implementation_steps"] and not spec["affected_files"]
    assert spec["evidence_ids"] == ["EV-0001"]
    assert "The source declares ScreenState." in spec["current_behavior"]
    assert set(reasons) <= set(spec["blockers"])
    for filename in ("tickets.json", "tickets.md"):
        text = (tmp_path / filename).read_text()
        assert "The source declares ScreenState." in text and "EV-0001" in text
        assert all(reason in text for reason in reasons)
        assert "private-" not in text and "val state = ScreenState()" not in text


def test_rejected_revision_retains_prior_steps_and_unresolved_feedback(workflow, nodes, state):
    from langchain_core.exceptions import OutputParserException

    prior = make_refined()
    issue = make_issue(action="revise_ticket")
    nodes.refiner.refine.side_effect = [prior, OutputParserException("invalid revision")]
    nodes.individual_evaluator.evaluate.side_effect = [
        make_evaluation(issues=[issue]),
        make_evaluation(),
    ]
    result = run_workflow(workflow, state, max_revisions=1)
    assert result["status"] == "human_review_required"
    spec = result["refined_tickets"]["T01"].specification
    assert spec.status == "needs_investigation"
    assert spec.implementation_steps == prior.specification.implementation_steps
    assert issue.description in spec.open_questions
    assert prior.is_ready


def test_structural_summary_permission_is_per_run(workflow, nodes, state):
    result = run_workflow(workflow, state, allow_structural_summary=True, allow_source_access=False)
    assert result["status"] == "source_access_required"
    assert result["allow_structural_summary"] is True
    nodes.investigator.investigate.assert_not_called()
    next_run = run_workflow(workflow, state)
    assert next_run["allow_structural_summary"] is False
