"""Deterministic evaluation of refined engineering tickets."""

from architera.codebase.policy import AccessPolicy
from architera.investigation.validator import InvestigationValidator
from architera.models.evaluation.scoped import EvaluationIssue
from architera.models.investigation.result import InvestigationResult
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.ticket.draft import DraftTicket
from architera.models.ticket.refined import RefinedTicket
from architera.ticket.refinement_validator import RefinementValidator


class RefinedTicketValidator:
    """Validate final tickets before semantic evaluation."""

    def __init__(self) -> None:
        self.refinement_validator = RefinementValidator()
        self.investigation_validator = InvestigationValidator()

    def validate(
        self,
        draft: DraftTicket,
        ticket: RefinedTicket,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
    ) -> list[EvaluationIssue]:
        issues: list[EvaluationIssue] = []

        if ticket.draft != draft:
            issues.append(
                self._issue(
                    draft.id,
                    "scope",
                    "Original draft metadata was modified.",
                    "Restore the original draft and dependencies.",
                    "revise_ticket",
                )
            )

        if scope.status == "unresolved":
            issues.append(
                self._issue(
                    draft.id,
                    "scope",
                    "The modernization scope is unresolved.",
                    "Resolve scope boundaries before refinement.",
                    "human_review",
                )
            )

        if investigation.ticket_id != draft.id:
            issues.append(
                self._issue(
                    draft.id,
                    "grounding",
                    "Investigation belongs to another ticket.",
                    "Collect evidence for the correct ticket.",
                    "reinvestigate",
                )
            )

            return issues

        if ticket.investigation_status != investigation.status:
            issues.append(
                self._issue(
                    draft.id,
                    "readiness",
                    "Investigation status is inconsistent.",
                    "Restore the actual investigation status.",
                    "revise_ticket",
                )
            )

        investigation_errors = self.investigation_validator.validate(
            ticket=draft,
            assessment=investigation.assessment,
            evidence=investigation.evidence,
        )

        for error in investigation_errors:
            issues.append(
                self._issue(
                    draft.id,
                    "grounding",
                    error,
                    "Correct the investigation result.",
                    "reinvestigate",
                )
            )

        evidence_ids = [evidence.id for evidence in investigation.evidence]

        if len(evidence_ids) != len(set(evidence_ids)):
            issues.append(
                self._issue(
                    draft.id,
                    "grounding",
                    "Duplicate investigation evidence identifiers.",
                    "Rebuild the evidence collection.",
                    "reinvestigate",
                )
            )

        policy = AccessPolicy(
            allowed_components=scope.investigation_paths(request.allow_supporting_changes)
        )

        for evidence in investigation.evidence:
            if not policy.permits_path(evidence.path):
                issues.append(
                    self._issue(
                        draft.id,
                        "scope",
                        "Investigation contains out-of-scope evidence.",
                        "Investigate only permitted components.",
                        "human_review",
                    )
                )

        if investigation.status == "completed" and (
            not investigation.evidence
            or any(
                answer.status != "answered" for answer in investigation.assessment.question_answers
            )
        ):
            issues.append(
                self._issue(
                    draft.id,
                    "readiness",
                    "Completed investigation contains unresolved evidence.",
                    "Correct investigation readiness.",
                    "reinvestigate",
                )
            )

        refinement_errors = self.refinement_validator.validate(
            ticket=draft,
            investigation=investigation,
            request=request,
            scope=scope,
            specification=ticket.specification,
        )

        for error in refinement_errors:
            issues.append(
                self._issue(
                    draft.id,
                    "completeness",
                    error,
                    "Correct the ticket specification.",
                    "revise_ticket",
                )
            )

        status = ticket.specification.status

        if status == "needs_investigation":
            issues.append(
                self._issue(
                    draft.id,
                    "readiness",
                    "The ticket requires additional investigation.",
                    "Review the open questions before implementing the remaining steps.",
                    "reinvestigate",
                    severity="warning" if investigation.evidence else "error",
                )
            )

        if status == "blocked":
            issues.append(
                self._issue(
                    draft.id,
                    "readiness",
                    "The ticket is blocked.",
                    "Review the reported blockers.",
                    "human_review",
                )
            )

        return issues

    def _issue(
        self,
        ticket_id,
        category,
        description,
        recommendation,
        action,
        severity="error",
    ) -> EvaluationIssue:
        """Build a deterministic quality finding."""
        return EvaluationIssue(
            ticket_ids=[ticket_id],
            category=category,
            severity=severity,
            description=description,
            recommendation=recommendation,
            action=action,
            evidence_references=[],
            source="deterministic",
        )
