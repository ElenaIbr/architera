"""Tests for individual and batch scoped ticket evaluation."""

from unittest.mock import Mock

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import ValidationError

from architera.evaluation.batch_evaluator import BatchEvaluator
from architera.evaluation.individual import IndividualTicketEvaluator
from architera.evaluation.refined_validator import RefinedTicketValidator
from architera.evaluation.semantic import SemanticEvaluator
from architera.models.evaluation.scoped import (
    BatchEvaluationResult,
    EvaluationIssue,
    EvidenceReference,
    IndividualEvaluationResult,
    SemanticAssessment,
    SemanticIssue,
)
from architera.models.planning.request import ModernizationRequest
from architera.models.ticket.refined import RefinedTicket
from architera.models.ticket.refined_batch import RefinedTicketBatch
from test_draft_ticket_models import make_batch
from test_investigation import SOURCE_FILE, make_ticket
from test_plan_validator import (
    make_change,
    make_component,
    make_plan,
    make_roadmap,
    make_scope,
)
from test_ticket_refiner import (
    make_empty_investigation,
    make_investigation,
    make_specification,
)


def make_semantic_issue(**overrides):
    data = {
        "ticket_ids": ["T01"],
        "category": "grounding",
        "severity": "error",
        "description": "Implementation assumption is unsupported.",
        "recommendation": "Verify the presentation contract.",
        "action": "reinvestigate",
        "evidence_references": [],
    }

    data.update(overrides)

    return SemanticIssue(**data)


def make_issue(**overrides):
    return EvaluationIssue(
        **make_semantic_issue(**overrides).model_dump(),
        source="semantic",
    )


def make_assessment(**overrides):
    data = {
        "summary": "Ticket quality assessment completed.",
        "issues": [],
        "strengths": ["Clear engineering objective."],
        "limitations": [],
    }

    data.update(overrides)

    return SemanticAssessment(**data)


def make_evaluation(**overrides):
    data = {
        "ticket_id": "T01",
        "summary": "Evaluation completed.",
        "issues": [],
        "strengths": [],
        "limitations": [],
        "semantic_evaluated": True,
    }

    data.update(overrides)

    return IndividualEvaluationResult(**data)


def make_refined(ticket=None, **specification_overrides):
    return RefinedTicket(
        draft=ticket if ticket is not None else make_ticket(),
        specification=make_specification(**specification_overrides),
        investigation_status="completed",
    )


def make_refined_batch(draft_batch=None, tickets=None):
    if draft_batch is None:
        draft_batch = make_batch(tickets=[make_ticket()])

    if tickets is None:
        tickets = [make_refined(ticket) for ticket in draft_batch.tickets]

    return RefinedTicketBatch(
        title=draft_batch.title,
        summary=draft_batch.summary,
        objective=draft_batch.objective,
        tickets=tickets,
        assumptions=[],
        risks=[],
    )


@pytest.fixture
def llm():
    model = Mock(spec=BaseChatModel)
    model.with_structured_output.return_value = Mock()
    return model


@pytest.fixture
def structured_llm(llm):
    return llm.with_structured_output.return_value


@pytest.fixture
def request_model():
    return ModernizationRequest(
        focus="Patient Cases",
        max_tickets=5,
    )


@pytest.fixture
def scope():
    return make_scope(
        primary_scope=[make_component(SOURCE_FILE)],
        supporting_scope=[],
    )


@pytest.fixture
def plan():
    return make_plan(changes=[make_change(target_components=[SOURCE_FILE])])


@pytest.fixture
def individual_inputs(request_model, scope):
    draft = make_ticket()

    return {
        "draft": draft,
        "ticket": make_refined(draft),
        "investigation": make_investigation(),
        "request": request_model,
        "scope": scope,
    }


@pytest.fixture
def batch_inputs(request_model, scope, plan):
    draft_batch = make_batch(tickets=[make_ticket()])

    return {
        "request": request_model,
        "scope": scope,
        "roadmap": make_roadmap(),
        "plan": plan,
        "draft_batch": draft_batch,
        "batch": make_refined_batch(draft_batch),
        "ticket_evaluations": [make_evaluation()],
    }


class TestEvaluationModels:
    def test_passes_without_errors(self):
        assert make_evaluation().passed

    def test_warning_does_not_block(self):
        evaluation = make_evaluation(issues=[make_issue(severity="warning")])

        assert evaluation.passed
        assert evaluation.warning_count == 1

    def test_error_blocks_evaluation(self):
        evaluation = make_evaluation(issues=[make_issue()])

        assert not evaluation.passed
        assert evaluation.error_count == 1

    def test_skipped_semantic_evaluation_cannot_pass(self):
        assert not make_evaluation(semantic_evaluated=False).passed

    def test_batch_aggregates_issues_and_feedback(self):
        result = BatchEvaluationResult(
            summary="Corrections required.",
            ticket_evaluations=[make_evaluation(issues=[make_issue()])],
            issues=[
                make_issue(
                    ticket_ids=["T02"],
                    action="revise_ticket",
                ),
                make_issue(
                    ticket_ids=[],
                    action="human_review",
                ),
            ],
            strengths=[],
            limitations=[],
            semantic_evaluated=True,
        )

        assert result.error_count == 3
        assert not result.passed
        assert result.tickets_requiring_revision == ["T02"]
        assert result.tickets_requiring_investigation == ["T01"]
        assert result.requires_human_review
        assert len(result.feedback_for("T01")) == 2

    def test_batch_without_evaluations_cannot_pass(self):
        result = BatchEvaluationResult(
            summary="Empty evaluation.",
            ticket_evaluations=[],
            issues=[],
            strengths=[],
            limitations=[],
            semantic_evaluated=True,
        )

        assert not result.passed

    def test_serialization_round_trip(self):
        original = make_evaluation(issues=[make_issue()])

        restored = IndividualEvaluationResult.model_validate_json(original.model_dump_json())

        assert restored == original


class TestRefinedTicketBatch:
    def test_valid_batch(self):
        batch = make_refined_batch()

        assert batch.ticket_count == 1
        assert batch.ready_count == 1
        assert batch.all_ready
        assert batch.initiative_ids == ["INIT-001"]
        assert batch.planned_change_ids == ["CHG-001"]

    def test_rejects_empty_batch(self):
        with pytest.raises(ValidationError):
            make_refined_batch(tickets=[])

    def test_rejects_duplicate_ids(self):
        with pytest.raises(
            ValidationError,
            match="Duplicate refined ticket",
        ):
            make_refined_batch(
                tickets=[
                    make_refined(),
                    make_refined(),
                ]
            )

    def test_rejects_unknown_dependencies(self):
        ticket = make_ticket().model_copy(update={"dependencies": ["T99"]})

        with pytest.raises(
            ValidationError,
            match="Unknown dependencies",
        ):
            make_refined_batch(tickets=[make_refined(ticket)])

    def test_rejects_self_dependency(self):
        ticket = make_ticket().model_copy(update={"dependencies": ["T01"]})

        with pytest.raises(
            ValidationError,
            match="depends on itself",
        ):
            make_refined_batch(tickets=[make_refined(ticket)])

    def test_rejects_cycles(self):
        first = make_ticket().model_copy(update={"dependencies": ["T02"]})

        second = make_ticket().model_copy(
            update={
                "id": "T02",
                "dependencies": ["T01"],
            }
        )

        with pytest.raises(
            ValidationError,
            match="Circular refined ticket",
        ):
            make_refined_batch(
                tickets=[
                    make_refined(first),
                    make_refined(second),
                ]
            )

    def test_reports_non_ready_tickets(self):
        batch = make_refined_batch(
            tickets=[
                make_refined(
                    status="blocked",
                    implementation_steps=[],
                    blockers=["Missing prerequisite."],
                )
            ]
        )

        assert batch.ready_count == 0
        assert not batch.all_ready


class TestRefinedTicketValidator:
    def test_accepts_valid_ticket(self, individual_inputs):
        assert RefinedTicketValidator().validate(**individual_inputs) == []

    def test_rejects_modified_draft(self, individual_inputs):
        modified = individual_inputs["draft"].model_copy(
            update={"title": "Changed ticket objective"}
        )

        individual_inputs["ticket"] = make_refined(modified)

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any("metadata was modified" in issue.description for issue in issues)

    def test_rejects_wrong_investigation(self, individual_inputs):
        individual_inputs["investigation"] = make_investigation(ticket_id="T99")

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any(issue.action == "reinvestigate" for issue in issues)

    def test_rejects_unknown_evidence(self, individual_inputs):
        individual_inputs["ticket"] = make_refined(evidence_ids=["EV-9999"])

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any("unknown evidence" in issue.description for issue in issues)

    def test_blocks_ticket_requiring_investigation(self, individual_inputs):
        individual_inputs["ticket"] = make_refined(
            status="needs_investigation",
            implementation_steps=[],
            open_questions=["Verify navigation contract."],
        )

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any(
            issue.category == "readiness" and issue.action == "reinvestigate" for issue in issues
        )

    def test_routes_blocked_ticket_to_human_review(self, individual_inputs):
        individual_inputs["ticket"] = make_refined(
            status="blocked",
            implementation_steps=[],
            blockers=["External approval required."],
        )

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any(issue.action == "human_review" for issue in issues)

    def test_rejects_missing_source_evidence(self, individual_inputs):
        individual_inputs["investigation"] = make_empty_investigation()

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any("requires observed source evidence" in issue.description for issue in issues)

    def test_rejects_out_of_scope_evidence(self, individual_inputs):
        individual_inputs["scope"] = make_scope(
            primary_scope=[make_component("feature/other/File.kt")],
            supporting_scope=[],
        )

        issues = RefinedTicketValidator().validate(**individual_inputs)

        assert any("out-of-scope evidence" in issue.description for issue in issues)


class TestSemanticEvaluator:
    def test_accepts_valid_assessment(self, llm, structured_llm):
        expected = make_assessment()
        structured_llm.invoke.return_value = expected

        result = SemanticEvaluator(llm).evaluate(
            prompt_name="individual_evaluation",
            context="Test context",
            evidence_by_ticket={"T01": {"EV-0001"}},
            allow_batch_issues=False,
        )

        assert result == expected

    @pytest.mark.parametrize(
        "issue",
        [
            make_semantic_issue(ticket_ids=["T99"]),
            make_semantic_issue(ticket_ids=[]),
            make_semantic_issue(action="none"),
            make_semantic_issue(
                evidence_references=[
                    EvidenceReference(
                        ticket_id="T01",
                        evidence_id="EV-9999",
                    )
                ]
            ),
            make_semantic_issue(
                evidence_references=[
                    EvidenceReference(
                        ticket_id="T02",
                        evidence_id="EV-0001",
                    )
                ]
            ),
        ],
    )
    def test_corrects_invalid_assessment(self, llm, structured_llm, issue):
        valid = make_assessment()

        structured_llm.invoke.side_effect = [
            make_assessment(issues=[issue]),
            valid,
        ]

        result = SemanticEvaluator(llm).evaluate(
            prompt_name="individual_evaluation",
            context="Test context",
            evidence_by_ticket={"T01": {"EV-0001"}},
            allow_batch_issues=False,
        )

        assert result == valid
        assert structured_llm.invoke.call_count == 2

    def test_recovers_from_parser_error(self, llm, structured_llm):
        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            make_assessment(),
        ]

        SemanticEvaluator(llm).evaluate(
            prompt_name="individual_evaluation",
            context="Test context",
            evidence_by_ticket={"T01": {"EV-0001"}},
            allow_batch_issues=False,
        )

        assert structured_llm.invoke.call_count == 2

    def test_stops_after_correction_limit(self, llm, structured_llm):
        structured_llm.invoke.return_value = make_assessment(
            issues=[make_semantic_issue(ticket_ids=["T99"])]
        )

        with pytest.raises(
            ValueError,
            match="Semantic assessment validation failed",
        ):
            SemanticEvaluator(llm).evaluate(
                prompt_name="individual_evaluation",
                context="Test context",
                evidence_by_ticket={"T01": {"EV-0001"}},
                allow_batch_issues=False,
            )

        assert structured_llm.invoke.call_count == 2

    def test_rejects_negative_correction_limit(self, llm):
        with pytest.raises(ValueError):
            SemanticEvaluator(
                llm,
                max_corrections=-1,
            )

    def test_accepts_batch_wide_human_review(self, llm, structured_llm):
        assessment = make_assessment(
            issues=[
                make_semantic_issue(
                    ticket_ids=[],
                    action="human_review",
                )
            ]
        )

        structured_llm.invoke.return_value = assessment

        result = SemanticEvaluator(llm).evaluate(
            prompt_name="batch_evaluation",
            context="Test context",
            evidence_by_ticket={"T01": {"EV-0001"}},
            allow_batch_issues=True,
        )

        assert result == assessment


class TestIndividualTicketEvaluator:
    def test_passes_valid_ticket(self, llm, structured_llm, individual_inputs):
        structured_llm.invoke.return_value = make_assessment()

        result = IndividualTicketEvaluator(llm=llm).evaluate(**individual_inputs)

        assert result.passed
        assert result.semantic_evaluated
        assert result.ticket_id == "T01"

    def test_skips_llm_when_deterministic_validation_fails(
        self, llm, structured_llm, individual_inputs
    ):
        individual_inputs["ticket"] = make_refined(evidence_ids=["EV-9999"])

        result = IndividualTicketEvaluator(llm=llm).evaluate(**individual_inputs)

        assert not result.passed
        assert not result.semantic_evaluated
        assert result.issues[0].source == "deterministic"

        structured_llm.invoke.assert_not_called()

    def test_semantic_issue_blocks_ticket(self, llm, structured_llm, individual_inputs):
        structured_llm.invoke.return_value = make_assessment(issues=[make_semantic_issue()])

        result = IndividualTicketEvaluator(llm=llm).evaluate(**individual_inputs)

        assert not result.passed
        assert result.semantic_evaluated
        assert result.issues[0].source == "semantic"
        assert result.issues[0].action == "reinvestigate"

    def test_passes_source_evidence_to_evaluator(self, llm, structured_llm, individual_inputs):
        structured_llm.invoke.return_value = make_assessment()

        IndividualTicketEvaluator(llm=llm).evaluate(**individual_inputs)

        messages = structured_llm.invoke.call_args.args[0]
        context = messages[1].content

        assert context.count(individual_inputs["draft"].model_dump_json()) == 1
        assert individual_inputs["investigation"].model_dump_json() in context
        assert "<original_draft>" in context
        assert "<investigation_result>" in context
        assert "<refined_ticket>" in context
        assert "EV-0001" in context
        assert "ScreenState" in context


class TestBatchEvaluator:
    @pytest.fixture
    def independent(self, batch_inputs):
        del batch_inputs["roadmap"]
        batch_inputs["plan"].changes[0].initiative_ids = []
        batch_inputs["draft_batch"].tickets[0].initiative_ids = []
        batch_inputs["batch"] = make_refined_batch(draft_batch=batch_inputs["draft_batch"])
        return batch_inputs

    def test_independent_batch(self, llm, structured_llm, independent):
        structured_llm.invoke.return_value = make_assessment()
        result = BatchEvaluator(llm=llm).evaluate(**independent)
        assert result.passed and result.semantic_evaluated
        assert result.all_issues == []
        structured_llm.invoke.assert_called_once()
        context = structured_llm.invoke.call_args.args[0][1].content
        for field in ("request", "scope", "plan", "batch"):
            assert independent[field].model_dump_json() in context
        assert independent["draft_batch"].tickets[0].model_dump_json() in context
        assert "<individual_evaluations>" in context
        assert "<modernization_roadmap>" not in context

    @pytest.mark.parametrize("with_roadmap", [False, True])
    def test_rejects_matching_but_invalid_links(
        self, llm, structured_llm, batch_inputs, with_roadmap
    ):
        if not with_roadmap:
            del batch_inputs["roadmap"]
        batch_inputs["plan"].changes[0].initiative_ids = ["INIT-999"]
        batch_inputs["draft_batch"].tickets[0].initiative_ids = ["INIT-999"]
        batch_inputs["batch"] = make_refined_batch(draft_batch=batch_inputs["draft_batch"])
        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)
        assert not result.passed and result.requires_human_review
        assert any("roadmap" in issue.description for issue in result.issues)
        structured_llm.invoke.assert_not_called()

    def test_independent_revision_feedback(self, llm, structured_llm, independent):
        structured_llm.invoke.return_value = make_assessment(
            issues=[make_semantic_issue(action="revise_ticket")]
        )
        result = BatchEvaluator(llm=llm).evaluate(**independent)
        assert not result.passed
        assert result.tickets_requiring_revision == ["T01"]
        structured_llm.invoke.assert_called_once()

    def test_independent_parser_failure(self, llm, structured_llm, independent):
        structured_llm.invoke.side_effect = OutputParserException("Invalid output")
        result = BatchEvaluator(llm=llm).evaluate(**independent)
        assert not result.passed and not result.semantic_evaluated
        assert structured_llm.invoke.call_count == 2

    def test_independent_provider_failure(self, llm, structured_llm, independent):
        structured_llm.invoke.side_effect = RuntimeError("Unavailable")
        with pytest.raises(RuntimeError, match="Unavailable"):
            BatchEvaluator(llm=llm).evaluate(**independent)
        structured_llm.invoke.assert_called_once()

    def test_passes_coherent_batch(self, llm, structured_llm, batch_inputs):
        structured_llm.invoke.return_value = make_assessment()

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert result.passed
        assert result.semantic_evaluated
        assert result.error_count == 0

    def test_rejects_missing_individual_evaluation(self, llm, structured_llm, batch_inputs):
        batch_inputs["ticket_evaluations"] = []

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed
        assert any("do not match refined tickets" in issue.description for issue in result.issues)

        structured_llm.invoke.assert_not_called()

    def test_rejects_duplicate_individual_evaluations(self, llm, structured_llm, batch_inputs):
        batch_inputs["ticket_evaluations"] = [
            make_evaluation(),
            make_evaluation(),
        ]

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed
        assert any("Duplicate individual" in issue.description for issue in result.issues)

        structured_llm.invoke.assert_not_called()

    def test_reviews_batch_despite_individual_error(self, llm, structured_llm, batch_inputs):
        batch_inputs["ticket_evaluations"] = [make_evaluation(issues=[make_issue()])]

        structured_llm.invoke.return_value = make_assessment()
        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed
        assert result.semantic_evaluated
        assert result.tickets_requiring_investigation == ["T01"]

        structured_llm.invoke.assert_called_once()

    def test_rejects_non_ready_ticket_even_with_passing_evaluation(
        self, llm, structured_llm, batch_inputs
    ):
        batch_inputs["batch"] = make_refined_batch(
            tickets=[
                make_refined(
                    status="blocked",
                    implementation_steps=[],
                    blockers=["Approval required."],
                )
            ]
        )

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed
        assert result.requires_human_review

        structured_llm.invoke.assert_not_called()

    def test_rejects_changed_batch_objective(self, llm, structured_llm, batch_inputs):
        batch_inputs["batch"] = batch_inputs["batch"].model_copy(
            update={"objective": "Unrelated modernization"}
        )

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed
        assert any("objective was modified" in issue.description for issue in result.issues)

        structured_llm.invoke.assert_not_called()

    def test_rejects_unexpected_refined_ticket(self, llm, structured_llm, batch_inputs):
        unexpected = make_ticket().model_copy(update={"id": "T99"})

        batch_inputs["batch"] = make_refined_batch(tickets=[make_refined(unexpected)])

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed

        descriptions = [issue.description for issue in result.issues]

        assert any("Missing refined tickets" in value for value in descriptions)

        assert any("Unexpected refined tickets" in value for value in descriptions)

        structured_llm.invoke.assert_not_called()

    def test_reports_cross_ticket_conflict(self, llm, structured_llm, batch_inputs):
        first = make_ticket()

        second = make_ticket().model_copy(
            update={
                "id": "T02",
                "planned_change_ids": ["CHG-002"],
                "initiative_ids": ["INIT-002"],
            }
        )

        draft_batch = make_batch(tickets=[first, second])

        batch_inputs["draft_batch"] = draft_batch
        batch_inputs["batch"] = make_refined_batch(draft_batch)

        batch_inputs["plan"] = make_plan(
            changes=[
                make_change(target_components=[SOURCE_FILE]),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                    target_components=[SOURCE_FILE],
                ),
            ]
        )

        batch_inputs["ticket_evaluations"] = [
            make_evaluation(),
            make_evaluation(ticket_id="T02"),
        ]

        structured_llm.invoke.return_value = make_assessment(
            issues=[
                make_semantic_issue(
                    ticket_ids=["T01", "T02"],
                    category="conflict",
                    action="revise_ticket",
                    description="Tickets propose conflicting state ownership.",
                )
            ]
        )

        result = BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        assert not result.passed
        assert result.semantic_evaluated
        assert result.tickets_requiring_revision == [
            "T01",
            "T02",
        ]

    def test_passes_batch_context_to_semantic_evaluator(self, llm, structured_llm, batch_inputs):
        structured_llm.invoke.return_value = make_assessment()

        BatchEvaluator(llm=llm).evaluate(**batch_inputs)

        messages = structured_llm.invoke.call_args.args[0]
        context = messages[1].content

        assert "<scoped_modernization_plan>" in context
        assert "<refined_ticket_batch>" in context
        assert "<individual_evaluations>" in context
        assert "<observed_evidence>" not in context


def test_grounded_partial_is_reviewed_without_becoming_ready(
    llm, structured_llm, individual_inputs, batch_inputs
):
    ticket = individual_inputs["ticket"]
    ticket.specification.status = "needs_investigation"
    ticket.specification.open_questions = ["What are the remaining caller constraints?"]
    ticket.investigation_status = "partial"
    individual_inputs["investigation"].status = "partial"
    structured_llm.invoke.return_value = make_assessment()
    evaluation = IndividualTicketEvaluator(llm).evaluate(**individual_inputs)
    assert evaluation.semantic_evaluated and evaluation.passed
    assert evaluation.warning_count == 1
    batch_inputs["ticket_evaluations"] = [evaluation]
    batch_inputs["batch"] = make_refined_batch(tickets=[ticket])
    batch = BatchEvaluator(llm).evaluate(**batch_inputs)
    assert batch.semantic_evaluated and batch.warning_count == 1
    assert not batch_inputs["batch"].all_ready


def test_rejected_semantic_output_is_never_passed_or_exported(
    llm, structured_llm, individual_inputs, batch_inputs
):
    structured_llm.invoke.return_value = make_assessment(
        issues=[make_semantic_issue(ticket_ids=["T99"])]
    )
    individual = IndividualTicketEvaluator(llm).evaluate(**individual_inputs)
    batch_inputs["ticket_evaluations"] = [individual]
    batch = BatchEvaluator(llm).evaluate(**batch_inputs)
    assert structured_llm.invoke.call_count == 4
    for result in (individual, batch):
        assert not result.passed and not result.semantic_evaluated
        assert result.limitations
        assert "T99" not in result.model_dump_json()
