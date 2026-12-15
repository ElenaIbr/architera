"""Deterministic validation of refined ticket specifications."""

from architera.codebase.policy import AccessPolicy
from architera.models.investigation.result import InvestigationResult
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.ticket.draft import DraftTicket
from architera.models.ticket.refined import TicketSpecification


class RefinementValidator:
    """Validate specifications against scope and investigation evidence."""

    def validate(
        self,
        ticket: DraftTicket,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
        specification: TicketSpecification,
    ) -> list[str]:
        errors: list[str] = []

        errors.extend(
            self._validate_readiness(
                ticket,
                investigation,
                specification,
            )
        )

        errors.extend(
            self._validate_evidence(
                investigation,
                specification,
            )
        )

        errors.extend(
            self._validate_files(
                investigation,
                request,
                scope,
                specification,
            )
        )

        errors.extend(
            self._validate_constraints(
                ticket,
                scope,
                specification,
            )
        )

        errors.extend(self._validate_content(specification))

        return errors

    def _validate_readiness(
        self,
        ticket: DraftTicket,
        investigation: InvestigationResult,
        specification: TicketSpecification,
    ) -> list[str]:
        errors: list[str] = []

        if specification.status != "ready":
            if specification.implementation_steps and (
                specification.status == "blocked" or ticket.task_type == "investigation"
            ):
                errors.append("These tickets must not contain implementation steps.")

            if specification.status == "blocked" and not any(
                blocker.strip() for blocker in specification.blockers
            ):
                errors.append("A blocked ticket must explain its blockers.")

            if specification.status == "needs_investigation" and not any(
                question.strip() for question in specification.open_questions
            ):
                errors.append("A ticket requiring investigation must identify its open questions.")

            return errors

        if not investigation.evidence:
            errors.append("A ready ticket requires observed source evidence.")

        if specification.blockers:
            errors.append("A ready ticket cannot contain blockers.")

        if specification.open_questions:
            errors.append("A ready ticket cannot contain unresolved questions.")

        if ticket.task_type != "investigation" and investigation.status != "completed":
            errors.append(
                "Implementation and testing tickets require "
                "completed investigation before becoming ready."
            )

        if ticket.task_type == "investigation":
            if specification.implementation_steps:
                errors.append("Investigation tickets must not prescribe implementation steps.")
        elif not specification.implementation_steps:
            errors.append("A ready implementation or testing ticket requires implementation steps.")

        required_fields = {
            "scope": specification.scope,
            "deliverables": specification.deliverables,
            "acceptance_criteria": specification.acceptance_criteria,
            "testing_requirements": specification.testing_requirements,
            "evidence_ids": specification.evidence_ids,
        }

        for field_name, values in required_fields.items():
            if not any(value.strip() for value in values):
                errors.append(f"A ready ticket requires meaningful {field_name}.")

        return errors

    def _validate_evidence(
        self,
        investigation: InvestigationResult,
        specification: TicketSpecification,
    ) -> list[str]:
        errors: list[str] = []

        known_ids = {evidence.id for evidence in investigation.evidence}

        referenced_ids = set(specification.evidence_ids)

        unknown_ids = referenced_ids - known_ids

        if unknown_ids:
            errors.append(f"Specification references unknown evidence: {sorted(unknown_ids)}.")

        for index, step in enumerate(
            specification.implementation_steps,
            start=1,
        ):
            step_ids = set(step.evidence_ids)

            if step_ids - known_ids:
                errors.append(f"Implementation step {index} references unknown evidence.")

            if step_ids - referenced_ids:
                errors.append(
                    f"Implementation step {index} references "
                    "evidence missing from the specification."
                )

            if not step.description.strip():
                errors.append(f"Implementation step {index} is blank.")

        return errors

    def _validate_files(
        self,
        investigation: InvestigationResult,
        request: ModernizationRequest,
        scope: ResolvedScope,
        specification: TicketSpecification,
    ) -> list[str]:
        errors: list[str] = []

        policy = AccessPolicy(
            allowed_components=scope.modification_paths(request.allow_supporting_changes)
        )

        observed_paths = {evidence.path for evidence in investigation.evidence}

        for path in specification.affected_files:
            if not policy.permits_path(path):
                errors.append(f"Affected file is outside permitted scope: {path}.")

            if path not in observed_paths:
                errors.append(f"Affected file was not observed: {path}.")

        if len(specification.affected_files) != len(set(specification.affected_files)):
            errors.append("Specification contains duplicate affected files.")

        return errors

    def _validate_constraints(
        self,
        ticket: DraftTicket,
        scope: ResolvedScope,
        specification: TicketSpecification,
    ) -> list[str]:
        errors: list[str] = []

        required_constraints = set(ticket.constraints) | set(scope.constraints)

        required_exclusions = set(ticket.out_of_scope) | set(scope.out_of_scope)

        missing_constraints = required_constraints - set(specification.constraints)

        missing_exclusions = required_exclusions - set(specification.out_of_scope)

        if missing_constraints:
            errors.append(
                f"Specification omits required constraints: {sorted(missing_constraints)}."
            )

        if missing_exclusions:
            errors.append(f"Specification omits required exclusions: {sorted(missing_exclusions)}.")

        return errors

    def _validate_content(
        self,
        specification: TicketSpecification,
    ) -> list[str]:
        errors: list[str] = []

        required_text = {
            "description": specification.description,
            "current_behavior": specification.current_behavior,
            "expected_behavior": specification.expected_behavior,
        }

        for field_name, value in required_text.items():
            if not value.strip():
                errors.append(f"Specification contains an empty {field_name}.")

        return errors
