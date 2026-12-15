"""Validate investigation assessments against observed evidence."""

from collections import Counter

from architera.models.investigation.evidence import CodeEvidence
from architera.models.investigation.result import InvestigationAssessment
from architera.models.ticket.draft import DraftTicket


class InvestigationValidator:
    """Prevent unsupported evidence and question references."""

    def validate(
        self,
        ticket: DraftTicket,
        assessment: InvestigationAssessment,
        evidence: list[CodeEvidence],
    ) -> list[str]:
        errors: list[str] = []

        known_evidence_ids = {item.id for item in evidence}

        observed_paths = {item.path for item in evidence}

        if not assessment.summary.strip():
            errors.append("Investigation summary must not be blank.")

        expected_questions = Counter(ticket.investigation_questions)

        actual_questions = Counter(item.question for item in assessment.question_answers)

        if expected_questions != actual_questions:
            errors.append("Investigation must address every original question exactly once.")

        for finding in assessment.findings:
            unknown_ids = set(finding.evidence_ids) - known_evidence_ids

            if unknown_ids:
                errors.append(f"Finding references unknown evidence: {sorted(unknown_ids)}.")

            if not finding.description.strip():
                errors.append("Finding description must not be blank.")

            if not finding.relevance.strip():
                errors.append("Finding relevance must not be blank.")

        for answer in assessment.question_answers:
            unknown_ids = set(answer.evidence_ids) - known_evidence_ids

            if unknown_ids:
                errors.append(
                    f"Question answer references unknown evidence: {sorted(unknown_ids)}."
                )

            if answer.status != "unanswered" and not answer.evidence_ids:
                errors.append("Answered questions must reference evidence.")

            if not answer.answer.strip():
                errors.append("Question answer must not be blank.")

        unknown_files = set(assessment.relevant_files) - observed_paths

        if unknown_files:
            errors.append(f"Assessment references unobserved files: {sorted(unknown_files)}.")

        return errors
