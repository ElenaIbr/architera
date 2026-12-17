"""Evaluation of complete scoped modernization ticket batches."""

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel

from architera.context.budget import compact_json
from architera.evaluation.semantic import SemanticEvaluator
from architera.llm.factory import create_llm
from architera.models.evaluation.scoped import (
    BatchEvaluationResult,
    EvaluationIssue,
    IndividualEvaluationResult,
)
from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.ticket.draft_batch import DraftTicketBatch
from architera.models.ticket.refined_batch import RefinedTicketBatch
from architera.ticket.decomposition_validator import DecompositionValidator


class BatchEvaluator:
    """Evaluate cross-ticket consistency and iteration readiness."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        max_corrections: int = 1,
    ) -> None:
        self.llm = llm if llm is not None else create_llm()

        self.validator = DecompositionValidator()

        self.semantic = SemanticEvaluator(
            llm=self.llm,
            max_corrections=max_corrections,
        )

    def evaluate(
        self,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
        draft_batch: DraftTicketBatch,
        batch: RefinedTicketBatch,
        ticket_evaluations: list[IndividualEvaluationResult],
        roadmap: ModernizationRoadmap | None = None,
    ) -> BatchEvaluationResult:
        """Evaluate the complete modernization iteration."""
        issues = self._validate_batch(
            request=request,
            scope=scope,
            roadmap=roadmap,
            plan=plan,
            draft_batch=draft_batch,
            batch=batch,
            ticket_evaluations=ticket_evaluations,
        )

        # Invalid structures must never be submitted for semantic review.
        unsafe = any(
            issue.source == "deterministic"
            and issue.severity == "error"
            and issue.category != "readiness"
            for evaluation in ticket_evaluations
            for issue in evaluation.issues
        )
        if unsafe or any(issue.severity == "error" for issue in issues):
            return BatchEvaluationResult(
                summary=("The batch requires corrections before cross-ticket semantic evaluation."),
                ticket_evaluations=ticket_evaluations,
                issues=issues,
                strengths=[],
                limitations=[
                    "Batch semantic evaluation was skipped because "
                    "structural or individual evaluation failed."
                ],
                semantic_evaluated=False,
            )

        # Each refined ticket embeds its validated draft. The roadmap is only
        # needed for deterministic initiative checks.
        context = (
            "<modernization_request>\n"
            f"{request.model_dump_json()}\n"
            "</modernization_request>\n\n"
            "<resolved_scope>\n"
            f"{scope.model_dump_json()}\n"
            "</resolved_scope>\n\n"
            "<scoped_modernization_plan>\n"
            f"{plan.model_dump_json()}\n"
            "</scoped_modernization_plan>\n\n"
            "<refined_ticket_batch>\n"
            f"{batch.model_dump_json()}\n"
            "</refined_ticket_batch>\n\n"
            "<individual_evaluations>\n"
            f"{compact_json([item.model_dump(mode='json') for item in ticket_evaluations])}\n"
            "</individual_evaluations>"
        )

        try:
            assessment = self.semantic.evaluate(
                prompt_name="batch_evaluation",
                context=context,
                evidence_by_ticket={
                    ticket.id: set(ticket.specification.evidence_ids) for ticket in batch.tickets
                },
                allow_batch_issues=True,
            )
        except OutputParserException:
            return BatchEvaluationResult(
                ticket_evaluations=ticket_evaluations,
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

        return BatchEvaluationResult(
            summary=assessment.summary,
            ticket_evaluations=ticket_evaluations,
            issues=[*issues, *semantic_issues],
            strengths=assessment.strengths,
            limitations=assessment.limitations,
            semantic_evaluated=True,
        )

    def _validate_batch(
        self,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
        draft_batch: DraftTicketBatch,
        batch: RefinedTicketBatch,
        ticket_evaluations: list[IndividualEvaluationResult],
        roadmap: ModernizationRoadmap | None = None,
    ) -> list[EvaluationIssue]:
        issues: list[EvaluationIssue] = []

        def add_issue(
            description: str,
            recommendation: str,
            ticket_ids: list[str] | None = None,
            category: str = "completeness",
        ) -> None:
            issues.append(
                EvaluationIssue(
                    ticket_ids=ticket_ids or [],
                    category=category,
                    severity="error",
                    description=description,
                    recommendation=recommendation,
                    action="human_review",
                    evidence_references=[],
                    source="deterministic",
                )
            )

        original_errors = self.validator.validate(
            request=request,
            scope=scope,
            roadmap=roadmap,
            plan=plan,
            batch=draft_batch,
        )

        for error in original_errors:
            add_issue(
                error,
                "Correct the draft batch before refinement.",
            )

        if scope.status == "unresolved":
            add_issue(
                "The modernization scope is unresolved.",
                "Resolve the modernization scope.",
                category="scope",
            )

        original_tickets = {ticket.id: ticket for ticket in draft_batch.tickets}

        refined_tickets = {ticket.id: ticket for ticket in batch.tickets}

        original_ids = set(original_tickets)
        refined_ids = set(refined_tickets)

        missing_ids = original_ids - refined_ids
        unexpected_ids = refined_ids - original_ids

        if missing_ids:
            add_issue(
                f"Missing refined tickets: {sorted(missing_ids)}.",
                "Refine every original draft ticket.",
                sorted(missing_ids),
            )

        if unexpected_ids:
            add_issue(
                f"Unexpected refined tickets: {sorted(unexpected_ids)}.",
                "Remove tickets absent from the draft batch.",
                sorted(unexpected_ids),
            )

        if batch.ticket_count > request.max_tickets:
            add_issue(
                "Refined batch exceeds the ticket budget.",
                "Restore the permitted ticket count.",
            )

        if batch.objective != draft_batch.objective:
            add_issue(
                "The shared batch objective was modified.",
                "Preserve the original batch objective.",
                category="scope",
            )

        for ticket_id in sorted(original_ids & refined_ids):
            if refined_tickets[ticket_id].draft != original_tickets[ticket_id]:
                add_issue(
                    f"Original draft metadata changed for {ticket_id}.",
                    "Restore original ticket metadata.",
                    [ticket_id],
                    "scope",
                )

        expected_changes = {change.id for change in plan.changes}

        if set(batch.planned_change_ids) != expected_changes:
            add_issue(
                "Refined tickets do not cover the scoped plan.",
                "Restore complete planned change coverage.",
            )

        evaluation_ids = [result.ticket_id for result in ticket_evaluations]

        if len(evaluation_ids) != len(set(evaluation_ids)):
            add_issue(
                "Duplicate individual ticket evaluations.",
                "Provide exactly one evaluation per ticket.",
            )

        if set(evaluation_ids) != refined_ids:
            add_issue(
                "Individual evaluations do not match refined tickets.",
                "Evaluate every refined ticket exactly once.",
            )

        evaluations_by_id = {result.ticket_id: result for result in ticket_evaluations}

        for ticket in batch.tickets:
            evaluation = evaluations_by_id.get(ticket.id)

            if ticket.specification.status == "blocked" and evaluation and evaluation.passed:
                add_issue(
                    f"Blocked ticket {ticket.id} has a passing evaluation.",
                    "Review the reported blockers.",
                    [ticket.id],
                    "readiness",
                )

        return issues
