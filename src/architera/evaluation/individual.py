"""Individual semantic evaluation of refined engineering tickets."""

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel

from architera.evaluation.refined_validator import RefinedTicketValidator
from architera.evaluation.semantic import SemanticEvaluator
from architera.llm.factory import create_llm
from architera.models.evaluation.scoped import (
    EvaluationIssue,
    IndividualEvaluationResult,
)
from architera.models.investigation.result import InvestigationResult
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.ticket.draft import DraftTicket
from architera.models.ticket.refined import RefinedTicket


class IndividualTicketEvaluator:
    """Evaluate one refined ticket against its original evidence."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        max_corrections: int = 1,
    ) -> None:
        self.llm = llm if llm is not None else create_llm()

        self.validator = RefinedTicketValidator()

        self.semantic = SemanticEvaluator(
            llm=self.llm,
            max_corrections=max_corrections,
        )

    def evaluate(
        self,
        draft: DraftTicket,
        ticket: RefinedTicket,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
    ) -> IndividualEvaluationResult:
        """Evaluate deterministic and semantic ticket quality."""
        issues = self.validator.validate(
            draft=draft,
            ticket=ticket,
            investigation=investigation,
            request=request,
            scope=scope,
        )

        if any(issue.severity == "error" for issue in issues):
            return IndividualEvaluationResult(
                ticket_id=draft.id,
                summary="Deterministic ticket evaluation failed.",
                issues=issues,
                strengths=[],
                limitations=[
                    "Semantic evaluation was skipped because deterministic validation failed."
                ],
                semantic_evaluated=False,
            )

        context = (
            "<modernization_request>\n"
            f"{request.model_dump_json()}\n"
            "</modernization_request>\n\n"
            "<resolved_scope>\n"
            f"{scope.model_dump_json()}\n"
            "</resolved_scope>\n\n"
            "<original_draft>\n"
            f"{draft.model_dump_json()}\n"
            "</original_draft>\n\n"
            "<investigation_result>\n"
            f"{investigation.model_dump_json()}\n"
            "</investigation_result>\n\n"
            "<refined_ticket>\n"
            f"{ticket.model_dump_json(exclude={'draft'})}\n"
            "</refined_ticket>"
        )

        try:
            assessment = self.semantic.evaluate(
                prompt_name="individual_evaluation",
                context=context,
                evidence_by_ticket={draft.id: {evidence.id for evidence in investigation.evidence}},
                allow_batch_issues=False,
            )
        except OutputParserException:
            return IndividualEvaluationResult(
                ticket_id=draft.id,
                summary="Semantic review failed validation.",
                issues=issues,
                strengths=[],
                limitations=["Manual review is required."],
                semantic_evaluated=False,
            )

        semantic_issues = [
            EvaluationIssue(
                **issue.model_dump(),
                source="semantic",
            )
            for issue in assessment.issues
        ]

        return IndividualEvaluationResult(
            ticket_id=draft.id,
            summary=assessment.summary,
            issues=[*issues, *semantic_issues],
            strengths=assessment.strengths,
            limitations=assessment.limitations,
            semantic_evaluated=True,
        )
