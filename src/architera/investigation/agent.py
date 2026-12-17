"""Bounded tool-calling agent for targeted repository investigation."""

import json

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from pydantic import ValidationError

from architera.codebase.tools import CodebaseTools
from architera.context.budget import ContextBudget, check_history, fit_messages, tool_definitions
from architera.context.build_versions import version_context, version_errors
from architera.investigation.collector import EvidenceCollector
from architera.investigation.config import InvestigationConfig
from architera.investigation.toolset import build_investigation_tools
from architera.investigation.validator import InvestigationValidator
from architera.llm.factory import create_llm
from architera.models.evaluation.scoped import EvaluationIssue
from architera.models.investigation.result import (
    InvestigationAssessment,
    InvestigationResult,
    QuestionAnswer,
)
from architera.models.ticket.draft import DraftTicket
from architera.prompts.loader import load_prompt


class InvestigationAgent:
    """Investigate a draft ticket using bounded read-only tools."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        config: InvestigationConfig | None = None,
        validator: InvestigationValidator | None = None,
    ) -> None:
        self.llm = llm if llm is not None else create_llm()
        self.budget = ContextBudget()

        self.config = config if config is not None else InvestigationConfig()

        self.validator = validator if validator is not None else InvestigationValidator()

    def investigate(
        self,
        ticket: DraftTicket,
        codebase: CodebaseTools,
        *,
        versions: dict[str, str] | None = None,
        feedback: list[EvaluationIssue] | None = None,
        previous_investigation: InvestigationResult | None = None,
    ) -> InvestigationResult:
        """Collect evidence and produce a validated assessment."""
        codebase.access.require_source_access()

        if codebase.access.policy.allowed_components is None:
            raise ValueError("Investigation requires explicit component boundaries.")

        if previous_investigation is not None and previous_investigation.ticket_id != ticket.id:
            raise ValueError("Previous investigation belongs to another ticket.")

        revision_context = self._build_revision_context(
            ticket,
            feedback,
            previous_investigation,
        )

        revision_context += version_context(versions)
        components = codebase.access.policy.allowed_components
        revision_context += (
            "\n<allowed_components>" + json.dumps(components) + "</allowed_components>"
        )
        collector = EvidenceCollector()

        tools = build_investigation_tools(
            codebase=codebase,
            collector=collector,
        )

        tools_by_name = {operation.name: operation for operation in tools}

        definitions = tool_definitions(tools)
        model = self.llm.bind_tools(tools)

        messages: list[BaseMessage] = [
            SystemMessage(content=load_prompt("investigation")),
            HumanMessage(
                content=f"<draft_ticket>\n{ticket.model_dump_json()}\n</draft_ticket>"
                + revision_context
            ),
        ]

        model_calls = 0
        tool_calls = 0
        output_chars = 0

        termination_reason = "model_call_limit"

        for _ in range(self.config.max_model_calls):
            check_history(messages, definitions, self.budget)
            response = model.invoke(messages)
            model_calls += 1

            if not isinstance(response, AIMessage):
                raise TypeError("Expected AIMessage from investigation model.")

            if not response.tool_calls:
                termination_reason = "agent_finished"
                break

            messages.append(response)

            for call in response.tool_calls:
                if tool_calls >= self.config.max_tool_calls:
                    termination_reason = "tool_call_limit"
                    break

                remaining = self.config.max_total_output_chars - output_chars

                if remaining <= 0:
                    termination_reason = "output_budget_exhausted"
                    break

                tool_calls += 1
                checkpoint = collector.checkpoint()

                operation = tools_by_name.get(call["name"])

                if operation is None:
                    output = '{"error":"Unknown tool."}'
                else:
                    try:
                        output = operation.invoke(call["args"])
                    except (ValueError, ValidationError, TypeError):
                        output = '{"error":"Tool arguments or repository access rejected."}'

                if not isinstance(output, str):
                    collector.rollback(checkpoint)
                    raise TypeError("Expected string tool output.")

                output_limit = min(
                    remaining,
                    self.config.max_tool_output_chars,
                )

                if len(output) > output_limit:
                    collector.rollback(checkpoint)

                    output = (
                        '{"error":"Tool output exceeds budget. '
                        'Use a narrower query or line range."}'
                    )

                    if len(output) > output_limit:
                        termination_reason = "output_budget_exhausted"
                        break

                output_chars += len(output)

                messages.append(
                    ToolMessage(
                        content=output,
                        tool_call_id=call["id"],
                    )
                )

            if termination_reason in {
                "tool_call_limit",
                "output_budget_exhausted",
            }:
                break

            if tool_calls >= self.config.max_tool_calls:
                termination_reason = "tool_call_limit"
                break

            if output_chars >= self.config.max_total_output_chars:
                termination_reason = "output_budget_exhausted"
                break

        evidence = collector.evidence

        if evidence:
            try:
                assessment, summary_calls = self._summarize(
                    ticket=ticket,
                    collector=collector,
                    revision_context=revision_context,
                    versions=versions,
                )
            except OutputParserException:
                # Keep only tool observations, never claims from a rejected summary.
                summary_calls = self.config.max_summary_corrections + 1
                assessment = self._empty_assessment(ticket)
                assessment.summary = (
                    "Source collected but the investigation summary failed validation."
                )
                assessment.limitations = [assessment.summary]
            model_calls += summary_calls
        else:
            assessment = self._empty_assessment(ticket)

        status = "partial"

        if not evidence:
            status = "insufficient_evidence"

        elif (
            termination_reason == "agent_finished"
            and assessment.question_answers
            and all(answer.status == "answered" for answer in assessment.question_answers)
        ):
            status = "completed"

        return InvestigationResult(
            ticket_id=ticket.id,
            status=status,
            termination_reason=termination_reason,
            assessment=assessment,
            evidence=evidence,
            model_calls=model_calls,
            tool_calls=tool_calls,
            output_chars=output_chars,
        )

    def _summarize(
        self,
        ticket: DraftTicket,
        collector: EvidenceCollector,
        revision_context: str = "",
        versions: dict[str, str] | None = None,
    ) -> tuple[InvestigationAssessment, int]:
        """Produce structured findings using observed evidence only."""
        model = self.llm.with_structured_output(InvestigationAssessment)

        evidence = collector.evidence

        context = (
            "<draft_ticket>\n"
            f"{ticket.model_dump_json()}\n"
            "</draft_ticket>\n\n"
            "<observed_evidence>\n"
            f"{json.dumps([item.model_dump() for item in evidence])}\n"
            "</observed_evidence>"
        )
        context += revision_context

        correction = ""

        for attempt in range(self.config.max_summary_corrections + 1):
            messages = fit_messages(
                "investigation_summary",
                load_prompt("investigation_summary"),
                [(context, 0)],
                correction,
                InvestigationAssessment,
                self.budget,
            )

            try:
                result = model.invoke(messages)
            except (OutputParserException, ValidationError):
                errors = ["Invalid structured investigation assessment."]
            else:
                if not isinstance(
                    result,
                    InvestigationAssessment,
                ):
                    raise TypeError("Expected InvestigationAssessment.")

                answered = {item.question for item in result.question_answers}
                for question in ticket.investigation_questions:
                    if question not in answered:
                        result.question_answers.append(
                            QuestionAnswer(
                                question=question,
                                status="unanswered",
                                answer="No answer was provided by the investigation.",
                                evidence_ids=[],
                            )
                        )
                errors = self.validator.validate(
                    ticket=ticket,
                    assessment=result,
                    evidence=evidence,
                )

                errors.extend(
                    version_errors(
                        versions,
                        [
                            result.summary,
                            *(item.description for item in result.findings),
                            *(
                                item.answer
                                for item in result.question_answers
                                if item.status == "answered"
                            ),
                        ],
                    )
                )
                if not errors:
                    return result, attempt + 1

            correction = (
                "\n\n<validation_errors>\n"
                f"{json.dumps(errors)}\n"
                "</validation_errors>\n"
                "Correct all errors using only observed evidence."
            )

        raise OutputParserException(
            "Investigation assessment validation failed: " + "; ".join(errors)
        )

    def _empty_assessment(
        self,
        ticket: DraftTicket,
    ) -> InvestigationAssessment:
        """Return a conservative result without source evidence."""
        return InvestigationAssessment(
            summary=("Investigation did not collect usable source evidence."),
            findings=[],
            question_answers=[
                QuestionAnswer(
                    question=question,
                    status="unanswered",
                    answer="Insufficient source evidence.",
                    evidence_ids=[],
                )
                for question in ticket.investigation_questions
            ],
            relevant_files=[],
            risks=["Implementation assumptions remain unverified."],
            limitations=["No usable source evidence was collected."],
            recommendations=["Investigate the unresolved questions before implementation."],
        )

    def _build_revision_context(
        self,
        ticket: DraftTicket,
        feedback: list[EvaluationIssue] | None,
        previous_investigation: InvestigationResult | None,
    ) -> str:
        """Build targeted investigation revision context."""
        relevant_feedback = [
            issue.model_dump()
            for issue in feedback or []
            if not issue.ticket_ids or ticket.id in issue.ticket_ids
        ]

        if not relevant_feedback and previous_investigation is None:
            return ""

        previous_assessment = None

        if previous_investigation is not None:
            previous_assessment = {
                "status": previous_investigation.status,
                "summary": previous_investigation.assessment.summary,
                "unresolved_questions": [
                    answer.question
                    for answer in previous_investigation.assessment.question_answers
                    if answer.status != "answered"
                ],
                "limitations": previous_investigation.assessment.limitations,
            }

        payload = {
            "feedback": relevant_feedback,
            "previous_assessment": previous_assessment,
        }

        return (
            "\n\n<revision_context>\n"
            + json.dumps(payload, ensure_ascii=False)
            + "\n</revision_context>\n"
            "Address the evaluation feedback. "
            "Collect fresh evidence within permitted scope. "
            "Previous evidence is historical context only. "
            "Continue addressing every original investigation question."
        )
