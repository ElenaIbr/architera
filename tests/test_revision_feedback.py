"""Tests for evaluation-driven investigation and refinement."""

from unittest.mock import Mock

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage

from architera.investigation.agent import InvestigationAgent
from architera.models.planning.request import ModernizationRequest
from architera.models.ticket.refined import RefinedTicket
from architera.ticket.refiner import TicketRefiner
from test_codebase_tools import make_tools, write_file
from test_investigation import (
    SOURCE_FILE,
    make_assessment,
    make_ticket,
    make_tool_response,
)
from test_plan_validator import (
    make_change,
    make_component,
    make_plan,
    make_scope,
)
from test_scoped_evaluation import make_issue
from test_ticket_refiner import (
    make_empty_investigation,
    make_investigation,
    make_specification,
)


@pytest.fixture
def llm():
    model = Mock(spec=BaseChatModel)
    model.bind_tools.return_value = Mock()
    model.with_structured_output.return_value = Mock()

    return model


@pytest.fixture
def codebase(tmp_path):
    write_file(
        tmp_path,
        SOURCE_FILE,
        "class Screen\nval state = ScreenState()\n",
    )

    return make_tools(
        tmp_path,
        [SOURCE_FILE],
        allowed_components=("feature/cases",),
    )


@pytest.fixture
def refinement_inputs():
    return {
        "ticket": make_ticket(),
        "investigation": make_investigation(),
        "request": ModernizationRequest(),
        "scope": make_scope(
            primary_scope=[make_component(SOURCE_FILE)],
            supporting_scope=[],
        ),
        "plan": make_plan(changes=[make_change(target_components=[SOURCE_FILE])]),
    }


class TestInvestigationFeedback:
    def configure_model(self, llm):
        llm.bind_tools.return_value.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Investigation completed."),
        ]

        llm.with_structured_output.return_value.invoke.return_value = make_assessment()

    def test_receives_evaluation_feedback(self, llm, codebase):
        self.configure_model(llm)

        feedback = [
            make_issue(
                description="Investigate state ownership.",
                action="reinvestigate",
            )
        ]

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
            feedback=feedback,
        )

        first_call = llm.bind_tools.return_value.invoke.call_args_list[0]

        context = first_call.args[0][1].content

        assert "<revision_context>" in context
        assert "Investigate state ownership." in context
        assert result.status == "completed"

    def test_ignores_feedback_for_other_tickets(self, llm, codebase):
        self.configure_model(llm)

        InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
            feedback=[
                make_issue(
                    ticket_ids=["T99"],
                    description="Unrelated evaluation feedback.",
                )
            ],
        )

        first_call = llm.bind_tools.return_value.invoke.call_args_list[0]

        context = first_call.args[0][1].content

        assert "Unrelated evaluation feedback." not in context

    def test_accepts_batch_wide_feedback(self, llm, codebase):
        self.configure_model(llm)

        InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
            feedback=[
                make_issue(
                    ticket_ids=[],
                    action="human_review",
                    description="Review shared architecture constraints.",
                )
            ],
        )

        first_call = llm.bind_tools.return_value.invoke.call_args_list[0]

        assert "Review shared architecture constraints." in first_call.args[0][1].content

    def test_summary_receives_revision_feedback(self, llm, codebase):
        self.configure_model(llm)

        InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
            feedback=[make_issue(description="Verify state ownership.")],
        )

        messages = llm.with_structured_output.return_value.invoke.call_args.args[0]

        assert "Verify state ownership." in messages[1].content

    def test_rejects_unrelated_previous_investigation(self, llm, codebase):
        with pytest.raises(
            ValueError,
            match="belongs to another ticket",
        ):
            InvestigationAgent(llm=llm).investigate(
                make_ticket(),
                codebase,
                previous_investigation=make_investigation(ticket_id="T99"),
            )

        llm.bind_tools.assert_not_called()

    def test_previous_evidence_is_not_reused(self, llm, codebase):
        previous = make_investigation()

        llm.bind_tools.return_value.invoke.return_value = AIMessage(content="No new evidence.")

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
            previous_investigation=previous,
        )

        assert previous.evidence
        assert result.evidence == []
        assert result.status == "insufficient_evidence"

    def test_previous_assessment_is_available_as_context(self, llm, codebase):
        self.configure_model(llm)

        previous = make_investigation()

        InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
            previous_investigation=previous,
        )

        first_call = llm.bind_tools.return_value.invoke.call_args_list[0]

        context = first_call.args[0][1].content

        assert "previous_assessment" in context
        assert previous.assessment.summary in context


class TestRefinementFeedback:
    def test_receives_revision_feedback(self, llm, refinement_inputs):
        model = llm.with_structured_output.return_value
        model.invoke.return_value = make_specification()

        result = TicketRefiner(llm=llm).refine(
            **refinement_inputs,
            feedback=[
                make_issue(
                    action="revise_ticket",
                    description="Improve acceptance criteria.",
                )
            ],
        )

        messages = model.invoke.call_args.args[0]

        assert "<revision_context>" in messages[1].content
        assert "Improve acceptance criteria." in messages[1].content
        assert result.is_ready

    def test_receives_previous_specification(self, llm, refinement_inputs):
        model = llm.with_structured_output.return_value
        model.invoke.return_value = make_specification()

        previous = RefinedTicket(
            draft=refinement_inputs["ticket"],
            specification=make_specification(description="Previous specification description."),
            investigation_status="completed",
        )

        result = TicketRefiner(llm=llm).refine(
            **refinement_inputs,
            previous_ticket=previous,
        )

        messages = model.invoke.call_args.args[0]

        assert "Previous specification description." in messages[1].content

        assert result.is_ready

    def test_ignores_unrelated_feedback(self, llm, refinement_inputs):
        model = llm.with_structured_output.return_value
        model.invoke.return_value = make_specification()

        TicketRefiner(llm=llm).refine(
            **refinement_inputs,
            feedback=[
                make_issue(
                    ticket_ids=["T99"],
                    description="Unrelated feedback.",
                )
            ],
        )

        messages = model.invoke.call_args.args[0]

        assert "Unrelated feedback." not in messages[1].content

    def test_rejects_previous_ticket_with_different_draft(self, llm, refinement_inputs):
        previous = RefinedTicket(
            draft=make_ticket().model_copy(update={"id": "T99"}),
            specification=make_specification(),
            investigation_status="completed",
        )

        with pytest.raises(
            ValueError,
            match="belongs to another draft",
        ):
            TicketRefiner(llm=llm).refine(
                **refinement_inputs,
                previous_ticket=previous,
            )

        (llm.with_structured_output.return_value.invoke.assert_not_called())

    def test_revision_does_not_bypass_evidence_validation(self, llm, refinement_inputs):
        model = llm.with_structured_output.return_value

        model.invoke.side_effect = [
            make_specification(evidence_ids=["EV-9999"]),
            make_specification(),
        ]

        result = TicketRefiner(llm=llm).refine(
            **refinement_inputs,
            feedback=[
                make_issue(
                    description="Correct unsupported evidence.",
                    action="revise_ticket",
                )
            ],
        )

        assert result.is_ready
        assert model.invoke.call_count == 2

        messages = model.invoke.call_args.args[0]

        assert "<validation_errors>" in messages[1].content
        assert "<revision_context>" in messages[1].content

    def test_feedback_cannot_make_empty_investigation_ready(self, llm, refinement_inputs):
        refinement_inputs["investigation"] = make_empty_investigation()

        result = TicketRefiner(llm=llm).refine(
            **refinement_inputs,
            feedback=[
                make_issue(
                    action="revise_ticket",
                    description="Prepare implementation instructions.",
                )
            ],
        )

        assert not result.is_ready
        assert result.specification.implementation_steps == []

        (llm.with_structured_output.return_value.invoke.assert_not_called())
