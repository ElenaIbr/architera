"""Tests for evidence-grounded ticket refinement."""

from unittest.mock import Mock, patch

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import ValidationError

from architera.investigation.collector import EvidenceCollector
from architera.models.investigation.result import (
    InvestigationAssessment,
    InvestigationResult,
    QuestionAnswer,
)
from architera.models.planning.request import ModernizationRequest
from architera.models.ticket.refined import (
    ImplementationStep,
    RefinedTicket,
    TicketSpecification,
)
from architera.ticket.refinement_validator import RefinementValidator
from architera.ticket.refiner import TicketRefiner
from test_investigation import (
    QUESTION,
    SOURCE_FILE,
    make_assessment,
    make_read_result,
    make_ticket,
)
from test_plan_validator import (
    make_change,
    make_component,
    make_plan,
    make_scope,
)


def make_investigation(**overrides):
    collector = EvidenceCollector()
    collector.record_read(make_read_result())

    data = {
        "ticket_id": "T01",
        "status": "completed",
        "termination_reason": "agent_finished",
        "assessment": make_assessment(),
        "evidence": collector.evidence,
        "model_calls": 3,
        "tool_calls": 1,
        "output_chars": 200,
    }

    data.update(overrides)

    return InvestigationResult(**data)


def make_empty_investigation():
    assessment = InvestigationAssessment(
        summary="No usable source evidence.",
        findings=[],
        question_answers=[
            QuestionAnswer(
                question=QUESTION,
                status="unanswered",
                answer="Insufficient evidence.",
                evidence_ids=[],
            )
        ],
        relevant_files=[],
        risks=["Implementation is unverified."],
        limitations=["Source evidence unavailable."],
        recommendations=[],
    )

    return make_investigation(
        status="insufficient_evidence",
        assessment=assessment,
        evidence=[],
        tool_calls=0,
        output_chars=0,
    )


def make_specification(**overrides):
    data = {
        "status": "ready",
        "description": "Improve presentation state management.",
        "current_behavior": "The screen declares presentation state.",
        "expected_behavior": "Presentation state is independently testable.",
        "scope": ["Presentation state management"],
        "implementation_steps": [
            ImplementationStep(
                description="Extract presentation state ownership.",
                evidence_ids=["EV-0001"],
            )
        ],
        "affected_files": [SOURCE_FILE],
        "deliverables": ["Testable presentation state"],
        "acceptance_criteria": ["Existing screen behavior is preserved."],
        "testing_requirements": ["Add regression tests for presentation behavior."],
        "constraints": ["Preserve existing behavior."],
        "out_of_scope": ["Authentication"],
        "evidence_ids": ["EV-0001"],
        "assumptions": [],
        "risks": [],
        "blockers": [],
        "open_questions": [],
        "estimated_effort": "medium",
    }

    data.update(overrides)

    return TicketSpecification(**data)


@pytest.fixture
def ticket():
    return make_ticket()


@pytest.fixture
def investigation():
    return make_investigation()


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
def inputs(
    ticket,
    investigation,
    request_model,
    scope,
    plan,
):
    return {
        "ticket": ticket,
        "investigation": investigation,
        "request": request_model,
        "scope": scope,
        "plan": plan,
    }


@pytest.fixture
def llm():
    model = Mock(spec=BaseChatModel)
    model.with_structured_output.return_value = Mock()
    return model


@pytest.fixture
def structured_llm(llm):
    return llm.with_structured_output.return_value


class TestRefinedTicketModels:
    def test_preserves_original_ticket_metadata(self, ticket):
        result = RefinedTicket(
            draft=ticket,
            specification=make_specification(),
            investigation_status="completed",
        )

        assert result.id == ticket.id
        assert result.title == ticket.title
        assert result.dependencies == ticket.dependencies
        assert result.initiative_ids == ticket.initiative_ids
        assert result.planned_change_ids == ticket.planned_change_ids
        assert result.is_ready

    @pytest.mark.parametrize(
        "status",
        ["needs_investigation", "blocked"],
    )
    def test_non_ready_status(self, ticket, status):
        result = RefinedTicket(
            draft=ticket,
            specification=make_specification(status=status),
            investigation_status="partial",
        )

        assert not result.is_ready

    def test_rejects_unknown_status(self):
        with pytest.raises(ValidationError):
            make_specification(status="unknown")

    def test_requires_step_evidence(self):
        with pytest.raises(ValidationError):
            ImplementationStep(
                description="Extract state.",
                evidence_ids=[],
            )

    def test_serialization_round_trip(self, ticket):
        result = RefinedTicket(
            draft=ticket,
            specification=make_specification(),
            investigation_status="completed",
        )

        restored = RefinedTicket.model_validate_json(result.model_dump_json())

        assert restored == result


class TestRefinementValidator:
    @pytest.fixture
    def validator(self):
        return RefinementValidator()

    def validate(self, validator, inputs, specification):
        return validator.validate(
            ticket=inputs["ticket"],
            investigation=inputs["investigation"],
            request=inputs["request"],
            scope=inputs["scope"],
            specification=specification,
        )

    def test_accepts_valid_specification(self, validator, inputs):
        assert self.validate(validator, inputs, make_specification()) == []

    def test_rejects_unknown_evidence(self, validator, inputs):
        specification = make_specification(evidence_ids=["EV-0001", "EV-9999"])

        errors = self.validate(validator, inputs, specification)

        assert any("unknown evidence" in error for error in errors)

    def test_rejects_unknown_step_evidence(self, validator, inputs):
        specification = make_specification(
            implementation_steps=[
                ImplementationStep(
                    description="Modify state.",
                    evidence_ids=["EV-9999"],
                )
            ]
        )

        errors = self.validate(validator, inputs, specification)

        assert any("Implementation step 1 references unknown evidence" in error for error in errors)

    def test_requires_step_evidence_in_specification(self, validator, inputs):
        specification = make_specification(evidence_ids=[])

        errors = self.validate(validator, inputs, specification)

        assert any("evidence missing from the specification" in error for error in errors)

    def test_rejects_unobserved_file(self, validator, inputs):
        inputs["scope"] = make_scope(
            primary_scope=[
                make_component(
                    "feature/cases",
                    component_type="directory",
                )
            ],
            supporting_scope=[],
        )

        specification = make_specification(affected_files=["feature/cases/Unknown.kt"])

        errors = self.validate(validator, inputs, specification)

        assert any("was not observed" in error for error in errors)

    @pytest.mark.parametrize(
        "path",
        [
            "feature/auth/Login.kt",
            "../secret.txt",
            "/etc/passwd",
            ".env",
        ],
    )
    def test_rejects_out_of_scope_files(self, validator, inputs, path):
        specification = make_specification(affected_files=[path])

        errors = self.validate(validator, inputs, specification)

        assert any("outside permitted scope" in error for error in errors)

    def test_rejects_duplicate_affected_files(self, validator, inputs):
        specification = make_specification(affected_files=[SOURCE_FILE, SOURCE_FILE])

        errors = self.validate(validator, inputs, specification)

        assert any("duplicate affected files" in error for error in errors)

    def test_rejects_missing_constraints(self, validator, inputs):
        specification = make_specification(constraints=[])

        errors = self.validate(validator, inputs, specification)

        assert any("omits required constraints" in error for error in errors)

    def test_rejects_missing_exclusions(self, validator, inputs):
        specification = make_specification(out_of_scope=[])

        errors = self.validate(validator, inputs, specification)

        assert any("omits required exclusions" in error for error in errors)

    @pytest.mark.parametrize(
        "field",
        [
            "scope",
            "deliverables",
            "acceptance_criteria",
            "testing_requirements",
        ],
    )
    def test_requires_actionable_ready_content(self, validator, inputs, field):
        specification = make_specification(**{field: []})

        errors = self.validate(validator, inputs, specification)

        assert any(f"meaningful {field}" in error for error in errors)

    def test_requires_implementation_steps(self, validator, inputs):
        specification = make_specification(implementation_steps=[])

        errors = self.validate(validator, inputs, specification)

        assert any("requires implementation steps" in error for error in errors)

    def test_rejects_ready_ticket_with_blockers(self, validator, inputs):
        specification = make_specification(blockers=["Required API unavailable."])

        errors = self.validate(validator, inputs, specification)

        assert any("cannot contain blockers" in error for error in errors)

    def test_rejects_ready_ticket_with_open_questions(self, validator, inputs):
        specification = make_specification(open_questions=["Which API must be preserved?"])

        errors = self.validate(validator, inputs, specification)

        assert any("cannot contain unresolved questions" in error for error in errors)

    @pytest.mark.parametrize(
        "task_type",
        ["implementation", "testing"],
    )
    def test_rejects_incomplete_investigation_for_ready_ticket(self, validator, inputs, task_type):
        inputs["ticket"] = inputs["ticket"].model_copy(update={"task_type": task_type})

        inputs["investigation"] = make_investigation(status="partial")

        errors = self.validate(validator, inputs, make_specification())

        assert any("require completed investigation" in error for error in errors)

    def test_rejects_ready_ticket_without_evidence(self, validator, inputs):
        inputs["investigation"] = make_empty_investigation()

        errors = self.validate(validator, inputs, make_specification())

        assert any("requires observed source evidence" in error for error in errors)

    def test_accepts_non_ready_ticket(self, validator, inputs):
        specification = make_specification(
            status="needs_investigation",
            implementation_steps=[],
            open_questions=["Which API must be preserved?"],
        )

        assert self.validate(validator, inputs, specification) == []

    def test_requires_open_questions_for_investigation(self, validator, inputs):
        specification = make_specification(
            status="needs_investigation",
            implementation_steps=[],
            open_questions=[],
        )

        errors = self.validate(validator, inputs, specification)

        assert any("identify its open questions" in error for error in errors)

    def test_accepts_blocked_ticket(self, validator, inputs):
        specification = make_specification(
            status="blocked",
            implementation_steps=[],
            blockers=["Required dependency is unavailable."],
        )

        assert self.validate(validator, inputs, specification) == []

    def test_requires_blocker_description(self, validator, inputs):
        specification = make_specification(
            status="blocked",
            implementation_steps=[],
            blockers=[],
        )

        errors = self.validate(validator, inputs, specification)

        assert any("must explain its blockers" in error for error in errors)

    def test_rejects_implementation_steps_for_blocked_ticket(self, validator, inputs):
        specification = make_specification(
            status="blocked",
            blockers=["Missing prerequisite."],
        )

        errors = self.validate(validator, inputs, specification)

        assert any("must not contain implementation steps" in error for error in errors)

    def test_accepts_ready_investigation_task(self, validator, inputs):
        inputs["ticket"] = inputs["ticket"].model_copy(update={"task_type": "investigation"})

        inputs["investigation"] = make_investigation(status="partial")

        specification = make_specification(
            implementation_steps=[],
            deliverables=["Documented architectural decision"],
        )

        assert self.validate(validator, inputs, specification) == []

    def test_rejects_implementation_for_investigation_task(self, validator, inputs):
        inputs["ticket"] = inputs["ticket"].model_copy(update={"task_type": "investigation"})

        errors = self.validate(validator, inputs, make_specification())

        assert any("must not prescribe implementation steps" in error for error in errors)


class TestTicketRefiner:
    def test_configures_structured_output(self, llm):
        TicketRefiner(llm=llm)

        llm.with_structured_output.assert_called_once_with(TicketSpecification)

    def test_creates_default_llm(self, llm):
        with patch(
            "architera.ticket.refiner.create_llm",
            return_value=llm,
        ) as factory:
            refiner = TicketRefiner()

        factory.assert_called_once_with()
        assert refiner.llm is llm

    def test_accepts_injected_validator(self, llm):
        validator = Mock(spec=RefinementValidator)

        refiner = TicketRefiner(
            llm=llm,
            validator=validator,
        )

        assert refiner.validator is validator

    def test_rejects_negative_correction_limit(self, llm):
        with pytest.raises(ValueError):
            TicketRefiner(
                llm=llm,
                max_corrections=-1,
            )

    def test_refines_ticket(self, llm, structured_llm, inputs):
        specification = make_specification()

        structured_llm.invoke.return_value = specification

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert result.is_ready
        assert result.specification == specification
        assert result.id == inputs["ticket"].id
        assert result.draft == inputs["ticket"]

        structured_llm.invoke.assert_called_once()

    def test_preserves_original_draft(self, llm, structured_llm, inputs):
        structured_llm.invoke.return_value = make_specification()

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert result.draft is not inputs["ticket"]

        result.draft.dependencies.append("T99")

        assert "T99" not in inputs["ticket"].dependencies

    def test_passes_observed_evidence_to_model(self, llm, structured_llm, inputs):
        structured_llm.invoke.return_value = make_specification()

        TicketRefiner(llm=llm).refine(**inputs)

        messages = structured_llm.invoke.call_args.args[0]
        context = messages[1].content

        expected_values = [
            "<modernization_request>",
            "<resolved_scope>",
            "<related_planned_changes>",
            "<draft_ticket>",
            "<investigation_result>",
            "EV-0001",
            SOURCE_FILE,
            "ScreenState",
            "CHG-001",
        ]

        for value in expected_values:
            assert value in context

    def test_returns_non_ready_ticket_without_evidence(self, llm, structured_llm, inputs):
        inputs["investigation"] = make_empty_investigation()

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert not result.is_ready
        assert result.specification.status == "needs_investigation"
        assert result.specification.implementation_steps == []
        assert result.specification.open_questions == [QUESTION]

        structured_llm.invoke.assert_not_called()

    def test_rejects_mismatched_ticket_id(self, llm, structured_llm, inputs):
        inputs["investigation"] = make_investigation(ticket_id="T99")

        with pytest.raises(
            ValueError,
            match="does not belong",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_not_called()

    def test_rejects_unknown_planned_change(self, llm, structured_llm, inputs):
        inputs["ticket"] = inputs["ticket"].model_copy(update={"planned_change_ids": ["CHG-999"]})

        with pytest.raises(
            ValueError,
            match="unknown planned changes",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_not_called()

    def test_rejects_inconsistent_initiative_references(self, llm, structured_llm, inputs):
        inputs["ticket"] = inputs["ticket"].model_copy(update={"initiative_ids": ["INIT-999"]})

        with pytest.raises(
            ValueError,
            match="initiative references are inconsistent",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_not_called()

    def test_rejects_unresolved_scope(self, llm, structured_llm, inputs):
        inputs["scope"] = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient evidence."],
        )

        with pytest.raises(
            ValueError,
            match="unresolved scope",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_not_called()

    def test_rejects_evidence_outside_scope_before_llm(self, llm, structured_llm, inputs):
        inputs["scope"] = make_scope(
            primary_scope=[make_component("feature/other/File.kt")],
            supporting_scope=[],
        )

        with pytest.raises(
            ValueError,
            match="evidence outside permitted scope",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_not_called()

    def test_rejects_duplicate_evidence_identifiers(self, llm, structured_llm, inputs):
        original = inputs["investigation"]

        inputs["investigation"] = original.model_copy(
            update={
                "evidence": [
                    original.evidence[0],
                    original.evidence[0],
                ]
            }
        )

        with pytest.raises(
            ValueError,
            match="duplicate evidence identifiers",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_not_called()

    def test_corrects_unknown_evidence(self, llm, structured_llm, inputs):
        invalid = make_specification(evidence_ids=["EV-9999"])

        valid = make_specification()

        structured_llm.invoke.side_effect = [
            invalid,
            valid,
        ]

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert result.specification == valid
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args.args[0]

        assert "<validation_errors>" in messages[1].content
        assert "unknown evidence" in messages[1].content

    def test_corrects_missing_constraints(self, llm, structured_llm, inputs):
        structured_llm.invoke.side_effect = [
            make_specification(constraints=[]),
            make_specification(),
        ]

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert result.is_ready
        assert structured_llm.invoke.call_count == 2

    def test_corrects_premature_readiness(self, llm, structured_llm, inputs):
        inputs["investigation"] = make_investigation(status="partial")

        structured_llm.invoke.side_effect = [
            make_specification(),
            make_specification(
                status="needs_investigation",
                implementation_steps=[],
                open_questions=["Verify remaining presentation contracts."],
            ),
        ]

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert not result.is_ready
        assert result.specification.status == "needs_investigation"
        assert structured_llm.invoke.call_count == 2

    def test_recovers_from_parser_error(self, llm, structured_llm, inputs):
        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            make_specification(),
        ]

        result = TicketRefiner(llm=llm).refine(**inputs)

        assert result.is_ready
        assert structured_llm.invoke.call_count == 2

    def test_stops_after_correction_limit(self, llm, structured_llm, inputs):
        structured_llm.invoke.return_value = make_specification(affected_files=["Unknown.kt"])

        with pytest.raises(
            ValueError,
            match="Ticket refinement validation failed",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        assert structured_llm.invoke.call_count == 3

    def test_zero_corrections_disables_retries(self, llm, structured_llm, inputs):
        structured_llm.invoke.return_value = make_specification(constraints=[])

        with pytest.raises(ValueError):
            TicketRefiner(
                llm=llm,
                max_corrections=0,
            ).refine(**inputs)

        structured_llm.invoke.assert_called_once()

    def test_rejects_unexpected_result_type(self, llm, structured_llm, inputs):
        structured_llm.invoke.return_value = {"status": "ready"}

        with pytest.raises(
            TypeError,
            match="Expected TicketSpecification",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

    def test_propagates_provider_error(self, llm, structured_llm, inputs):
        structured_llm.invoke.side_effect = RuntimeError("Provider unavailable")

        with pytest.raises(
            RuntimeError,
            match="Provider unavailable",
        ):
            TicketRefiner(llm=llm).refine(**inputs)

        structured_llm.invoke.assert_called_once()


def test_corrects_swapped_agp_version(inputs, llm, structured_llm):
    structured_llm.invoke.side_effect = [
        make_specification(current_behavior="Android Gradle Plugin 6.7.1"),
        make_specification(current_behavior="Android Gradle Plugin 4.2.2"),
    ]
    result = TicketRefiner(llm=llm).refine(
        **inputs, versions={"gradle_version": "6.7.1", "agp_version": "4.2.2"}
    )
    assert result.specification.current_behavior == "Android Gradle Plugin 4.2.2"
    assert "android_build_versions" in structured_llm.invoke.call_args.args[0][1].content


def test_partial_ticket_keeps_only_grounded_steps(inputs, llm, structured_llm):
    inputs["investigation"] = make_investigation(status="partial")
    answer = inputs["investigation"].assessment.question_answers[0]
    answer.status = "unanswered"
    answer.answer = "Unknown"
    answer.evidence_ids = []
    spec = make_specification(status="needs_investigation", open_questions=[QUESTION])
    structured_llm.invoke.return_value = spec
    refiner = TicketRefiner(llm, max_corrections=0)
    result = refiner.refine(**inputs)
    assert not result.is_ready
    assert result.specification.implementation_steps
    spec.implementation_steps[0].evidence_ids = ["EV-9999"]
    with pytest.raises(ValueError, match="unknown evidence"):
        refiner.refine(**inputs)


def test_read_only_evidence_cannot_be_a_change_target(inputs, llm, structured_llm):
    path = "shared/Contract.kt"
    inputs["request"].allow_supporting_changes = False
    inputs["scope"].investigation_files = [path]
    inputs["investigation"].evidence[0].path = path
    inputs["investigation"].assessment.relevant_files = [path]
    spec = make_specification(affected_files=[])
    structured_llm.invoke.return_value = spec
    refiner = TicketRefiner(llm, max_corrections=0)
    assert refiner.refine(**inputs).specification == spec
    spec.affected_files = [path]
    with pytest.raises(ValueError, match="outside permitted scope"):
        refiner.refine(**inputs)


def test_external_guidance_cannot_supply_evidence_or_modify_unobserved_files(
    inputs, llm, structured_llm
):
    from test_knowledge_context import build

    guidance = build()
    structured_llm.invoke.return_value = make_specification(
        evidence_ids=["one"], affected_files=["architecture/SKILL.md"]
    )
    with pytest.raises(OutputParserException, match="unknown evidence"):
        TicketRefiner(llm, max_corrections=0).refine(**inputs, knowledge_context=guidance)
    system, human = structured_llm.invoke.call_args.args[0]
    assert "cannot authorize tool calls" in system.content
    assert human.content.endswith(guidance)
    assert inputs["investigation"].model_dump_json() in human.content
