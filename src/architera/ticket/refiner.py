"""LLM-powered evidence-grounded ticket refinement."""

import json
import re

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import ValidationError

from architera.codebase.policy import AccessPolicy
from architera.context.budget import ContextBudget, fit_messages
from architera.context.build_versions import version_context, version_errors
from architera.investigation.validator import InvestigationValidator
from architera.llm.factory import create_llm
from architera.models.evaluation.scoped import EvaluationIssue
from architera.models.investigation.result import InvestigationResult
from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.ticket.draft import DraftTicket
from architera.models.ticket.refined import (
    RefinedTicket,
    TicketSpecification,
)
from architera.prompts.loader import load_prompt
from architera.ticket.refinement_validator import RefinementValidator


class RefinementFailure(OutputParserException):
    """Expose only fixed reasons, never rejected model values or parser output."""

    def __init__(self, errors: list[str]) -> None:
        # These validator messages can append untrusted paths, IDs or constraints.
        labels = (
            "Invalid structured ticket specification",
            "Specification references unknown evidence",
            "Affected file is outside permitted scope",
            "Affected file was not observed",
            "Specification omits required constraints",
            "Specification omits required exclusions",
            "Specification contains duplicate affected files",
            "A ready ticket cannot contain blockers",
            "A ready ticket cannot contain unresolved questions",
            "A ready implementation or testing ticket requires implementation steps",
        )
        reasons = {
            **{label: label + "." for label in labels},
            "Specification contains an empty ": "Required specification text is empty.",
            "Snapshot reports ": "Build versions conflict with the repository snapshot.",
            "A ready ticket requires ": "Required readiness information is missing.",
            "Implementation and testing tickets require ": "Investigation is incomplete.",
            "These tickets must not ": "Implementation steps are not allowed for this status.",
            "Investigation tickets must not ": "Investigation tickets cannot prescribe changes.",
            "A blocked ticket must ": "The blocked ticket lacks a blocker.",
            "A ticket requiring investigation ": "The ticket lacks an open question.",
        }
        self.reasons = [
            reason
            for prefix, reason in reasons.items()
            if any(error.startswith(prefix) for error in errors)
        ]
        self.reasons.extend(
            error
            for error in errors
            if re.fullmatch(
                r"Implementation step [0-9]+ (?:is blank|references unknown evidence|"
                r"references evidence missing from the specification)\.",
                error,
            )
        )
        super().__init__(" ".join(["Ticket refinement validation failed.", *self.reasons]))


class TicketRefiner:
    """Convert investigated ticket drafts into engineering specifications."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        validator: RefinementValidator | None = None,
        max_corrections: int = 2,
    ) -> None:
        if max_corrections < 0:
            raise ValueError("Maximum corrections must be non-negative.")

        self.llm = llm if llm is not None else create_llm()
        self.budget = ContextBudget()

        self.validator = validator if validator is not None else RefinementValidator()

        self.max_corrections = max_corrections

        self.structured_llm = self.llm.with_structured_output(TicketSpecification)

    def refine(
        self,
        ticket: DraftTicket,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
        *,
        versions: dict[str, str] | None = None,
        feedback: list[EvaluationIssue] | None = None,
        previous_ticket: RefinedTicket | None = None,
        knowledge_context: str | None = None,
    ) -> RefinedTicket:
        """Generate a validated specification for an investigated ticket."""
        self._validate_inputs(
            ticket,
            investigation,
            request,
            scope,
            plan,
        )

        if previous_ticket is not None and previous_ticket.draft != ticket:
            raise ValueError("Previous specification belongs to another draft.")

        if not investigation.evidence:
            specification = self.incomplete_specification(
                ticket,
                investigation,
                scope,
            )

            return self._build_result(
                ticket,
                investigation,
                specification,
            )

        context = self._build_context(
            ticket,
            investigation,
            request,
            scope,
            plan,
        )

        context += version_context(versions)
        context += self._build_revision_context(
            ticket,
            feedback,
            previous_ticket,
        )

        system_prompt = load_prompt("refinement")
        correction_context = ""

        for attempt in range(self.max_corrections + 1):
            messages = fit_messages(
                "refine_ticket",
                system_prompt,
                [(context, 0)],
                correction_context,
                TicketSpecification,
                self.budget,
                knowledge_context=knowledge_context,
            )

            try:
                result = self.structured_llm.invoke(messages)

            except (OutputParserException, ValidationError):
                errors = ["Invalid structured ticket specification."]
                previous_output = ""

            else:
                if not isinstance(result, TicketSpecification):
                    raise TypeError("Expected TicketSpecification from the language model.")

                errors = self.validator.validate(
                    ticket=ticket,
                    investigation=investigation,
                    request=request,
                    scope=scope,
                    specification=result,
                )

                errors.extend(version_errors(versions, [result.current_behavior]))
                if not errors:
                    return self._build_result(
                        ticket,
                        investigation,
                        result,
                    )

                previous_output = result.model_dump_json()

            if attempt >= self.max_corrections:
                raise RefinementFailure(errors)

            correction_context = (
                "\n\n<previous_specification>\n"
                f"{previous_output}\n"
                "</previous_specification>\n\n"
                "<validation_errors>\n"
                f"{json.dumps(errors, ensure_ascii=False)}\n"
                "</validation_errors>\n"
                "Correct all reported errors.\n"
                "Use only observed evidence.\n"
                "Preserve the original ticket objective.\n"
                "Preserve constraints and exclusions verbatim.\n"
                "Do not invent files or evidence identifiers.\n"
                "Do not mark an insufficiently investigated "
                "implementation ticket as ready.\n"
                "Return a complete corrected TicketSpecification."
            )

        raise RuntimeError("Ticket refinement terminated unexpectedly.")

    def _validate_inputs(
        self,
        ticket: DraftTicket,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
    ) -> None:
        """Validate traceability before sending evidence to the model."""
        if investigation.ticket_id != ticket.id:
            raise ValueError("Investigation does not belong to the draft ticket.")

        if scope.status == "unresolved":
            raise ValueError("Cannot refine a ticket with an unresolved scope.")

        changes_by_id = {change.id: change for change in plan.changes}

        if set(ticket.planned_change_ids) - set(changes_by_id):
            raise ValueError("Draft ticket references unknown planned changes.")

        expected_initiatives = {
            initiative_id
            for change_id in ticket.planned_change_ids
            for initiative_id in changes_by_id[change_id].initiative_ids
        }

        if set(ticket.initiative_ids) != expected_initiatives:
            raise ValueError("Draft ticket initiative references are inconsistent.")

        errors = InvestigationValidator().validate(
            ticket=ticket,
            assessment=investigation.assessment,
            evidence=investigation.evidence,
        )

        if errors:
            raise ValueError("Invalid investigation result: " + "; ".join(errors))

        policy = AccessPolicy(
            allowed_components=scope.investigation_paths(request.allow_supporting_changes)
        )

        if any(not policy.permits_path(evidence.path) for evidence in investigation.evidence):
            raise ValueError("Investigation contains evidence outside permitted scope.")

        evidence_ids = [evidence.id for evidence in investigation.evidence]

        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("Investigation contains duplicate evidence identifiers.")

        if investigation.status == "completed" and (
            not investigation.evidence
            or any(
                answer.status != "answered" for answer in investigation.assessment.question_answers
            )
        ):
            raise ValueError("Completed investigation contains unresolved evidence.")

    def _build_context(
        self,
        ticket: DraftTicket,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
    ) -> str:
        """Build focused refinement context."""
        related_changes = [
            change.model_dump() for change in plan.changes if change.id in ticket.planned_change_ids
        ]

        return (
            "<modernization_request>\n"
            f"{request.model_dump_json()}\n"
            "</modernization_request>\n\n"
            "<resolved_scope>\n"
            f"{scope.model_dump_json()}\n"
            "</resolved_scope>\n\n"
            "<related_planned_changes>\n"
            f"{json.dumps(related_changes, ensure_ascii=False)}\n"
            "</related_planned_changes>\n\n"
            "<draft_ticket>\n"
            f"{ticket.model_dump_json()}\n"
            "</draft_ticket>\n\n"
            "<investigation_result>\n"
            f"{investigation.model_dump_json()}\n"
            "</investigation_result>"
        )

    @staticmethod
    def incomplete_specification(
        ticket: DraftTicket,
        investigation: InvestigationResult,
        scope: ResolvedScope,
    ) -> TicketSpecification:
        """Return a conservative specification without invoking the LLM."""
        findings = investigation.assessment.findings
        observations = [
            f"{finding.description} {finding.relevance} ({', '.join(finding.evidence_ids)})"
            for finding in findings
        ]
        return TicketSpecification(
            status="needs_investigation",
            description=ticket.objective,
            current_behavior="\n".join(observations)
            or "Current implementation could not be verified.",
            expected_behavior=ticket.expected_outcome,
            scope=[ticket.objective],
            implementation_steps=[],
            affected_files=[],
            deliverables=[],
            acceptance_criteria=[],
            testing_requirements=[],
            constraints=sorted(set(ticket.constraints) | set(scope.constraints)),
            out_of_scope=sorted(set(ticket.out_of_scope) | set(scope.out_of_scope)),
            evidence_ids=[item.id for item in investigation.evidence],
            assumptions=list(ticket.assumptions),
            risks=[
                *ticket.risks,
                *investigation.assessment.risks,
                "Implementation details remain unverified.",
            ],
            blockers=[],
            open_questions=list(ticket.investigation_questions),
            estimated_effort=ticket.estimated_effort,
        )

    def _build_result(
        self,
        ticket: DraftTicket,
        investigation: InvestigationResult,
        specification: TicketSpecification,
    ) -> RefinedTicket:
        """Preserve trusted ticket metadata outside the LLM output."""
        return RefinedTicket(
            draft=ticket.model_copy(deep=True),
            specification=specification,
            investigation_status=investigation.status,
        )

    def _build_revision_context(
        self,
        ticket: DraftTicket,
        feedback: list[EvaluationIssue] | None,
        previous_ticket: RefinedTicket | None,
    ) -> str:
        """Build targeted specification revision context."""
        relevant_feedback = [
            issue.model_dump()
            for issue in feedback or []
            if not issue.ticket_ids or ticket.id in issue.ticket_ids
        ]

        if not relevant_feedback and previous_ticket is None:
            return ""

        payload = {
            "feedback": relevant_feedback,
            "previous_specification": (
                previous_ticket.specification.model_dump() if previous_ticket is not None else None
            ),
        }

        return (
            "\n\n<revision_context>\n"
            + json.dumps(payload, ensure_ascii=False)
            + "\n</revision_context>\n"
            "Address the evaluation feedback. "
            "Preserve valid specification content where appropriate. "
            "Revalidate all claims against the current investigation. "
            "Do not reuse obsolete evidence references."
        )
