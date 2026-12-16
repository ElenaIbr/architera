"""Shared structured semantic evaluation utilities."""

import json

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import ValidationError

from architera.context.budget import ContextBudget, fit_messages
from architera.models.evaluation.scoped import SemanticAssessment
from architera.prompts.loader import load_prompt


class SemanticEvaluator:
    """Generate bounded and validated semantic assessments."""

    def __init__(
        self,
        llm: BaseChatModel,
        max_corrections: int = 1,
    ) -> None:
        if max_corrections < 0:
            raise ValueError("Maximum corrections must be non-negative.")

        self.max_corrections = max_corrections

        self.structured_llm = llm.with_structured_output(SemanticAssessment)
        self.budget = ContextBudget()

    def evaluate(
        self,
        prompt_name: str,
        context: str,
        evidence_by_ticket: dict[str, set[str]],
        allow_batch_issues: bool,
    ) -> SemanticAssessment:
        """Generate a semantic assessment with validated references."""
        system_prompt = load_prompt(prompt_name)
        correction = ""

        for attempt in range(self.max_corrections + 1):
            messages = fit_messages(
                prompt_name,
                system_prompt,
                [(context, 0)],
                correction,
                SemanticAssessment,
                self.budget,
            )

            try:
                result = self.structured_llm.invoke(messages)

            except (OutputParserException, ValidationError):
                errors = ["Invalid structured semantic assessment."]

            else:
                if not isinstance(result, SemanticAssessment):
                    raise TypeError("Expected SemanticAssessment.")

                errors = self._validate(
                    result,
                    evidence_by_ticket,
                    allow_batch_issues,
                )

                if not errors:
                    return result

            if attempt >= self.max_corrections:
                raise OutputParserException(
                    "Semantic assessment validation failed: " + "; ".join(errors)
                )

            correction = (
                "\n\n<validation_errors>\n"
                f"{json.dumps(errors, ensure_ascii=False)}\n"
                "</validation_errors>\n"
                "Correct all reported errors.\n"
                "Use only known ticket and evidence identifiers.\n"
                "Return a complete corrected assessment."
            )

        raise RuntimeError("Semantic evaluation terminated unexpectedly.")

    def _validate(
        self,
        assessment: SemanticAssessment,
        evidence_by_ticket: dict[str, set[str]],
        allow_batch_issues: bool,
    ) -> list[str]:
        errors: list[str] = []

        if not assessment.summary.strip():
            errors.append("Assessment summary must not be blank.")

        known_ticket_ids = set(evidence_by_ticket)

        for issue in assessment.issues:
            issue_ticket_ids = set(issue.ticket_ids)

            if issue_ticket_ids - known_ticket_ids:
                errors.append("Issue references unknown tickets.")

            if len(issue.ticket_ids) != len(issue_ticket_ids):
                errors.append("Issue contains duplicate ticket references.")

            if not allow_batch_issues and (issue_ticket_ids != known_ticket_ids):
                errors.append("Individual issues must reference the evaluated ticket.")

            if issue.severity == "error" and issue.action == "none":
                errors.append("Blocking issues require a corrective action.")

            if not issue_ticket_ids and issue.action in {
                "revise_ticket",
                "reinvestigate",
            }:
                errors.append("Corrective actions require target tickets.")

            if not issue.description.strip():
                errors.append("Issue description must not be blank.")

            if not issue.recommendation.strip():
                errors.append("Issue recommendation must not be blank.")

            for reference in issue.evidence_references:
                if reference.ticket_id not in issue_ticket_ids:
                    errors.append("Evidence must belong to a referenced ticket.")

                known_evidence = evidence_by_ticket.get(
                    reference.ticket_id,
                    set(),
                )

                if reference.evidence_id not in known_evidence:
                    errors.append("Issue references unknown evidence.")

        return errors
