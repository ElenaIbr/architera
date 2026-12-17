"""Deterministic validation of modernization ticket decomposition."""

from architera.models.planning.plan import (
    ScopedModernizationPlan,
)
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.ticket.draft_batch import DraftTicketBatch
from architera.planning.plan_validator import PlanValidator
from architera.ticket.questions import investigation_barrier


class DecompositionValidator:
    """Validate draft ticket batches against modernization plans."""

    def validate(
        self,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
        batch: DraftTicketBatch,
        roadmap: ModernizationRoadmap | None = None,
    ) -> list[str]:
        """Return deterministic ticket decomposition errors."""
        errors: list[str] = []

        errors.extend(
            self._validate_ticket_budget(
                request=request,
                batch=batch,
            )
        )

        errors.extend(
            self._validate_plan_coverage(
                plan=plan,
                batch=batch,
            )
        )

        errors.extend(PlanValidator.validate_initiatives(roadmap=roadmap, plan=plan))

        errors.extend(
            self._validate_initiative_references(
                plan=plan,
                batch=batch,
            )
        )

        errors.extend(
            self._validate_candidate_components(
                request=request,
                scope=scope,
                batch=batch,
            )
        )

        errors.extend(
            self._validate_dependencies(
                plan=plan,
                batch=batch,
            )
        )

        errors.extend(self._validate_content(batch))

        return errors

    def _validate_ticket_budget(
        self,
        request: ModernizationRequest,
        batch: DraftTicketBatch,
    ) -> list[str]:
        """Ensure the batch respects the requested ticket limit."""
        if batch.ticket_count > request.max_tickets:
            return [
                f"The batch contains {batch.ticket_count} tickets, "
                f"exceeding the ticket budget of "
                f"{request.max_tickets}."
            ]

        return []

    def _validate_plan_coverage(
        self,
        plan: ScopedModernizationPlan,
        batch: DraftTicketBatch,
    ) -> list[str]:
        """Ensure every planned change is represented."""
        errors: list[str] = []

        known_change_ids = {change.id for change in plan.changes}

        covered_change_ids = set(batch.planned_change_ids)

        missing_change_ids = known_change_ids - covered_change_ids

        if missing_change_ids:
            errors.append(
                f"The ticket batch does not cover planned changes: {sorted(missing_change_ids)}."
            )

        for ticket in batch.tickets:
            unknown_change_ids = set(ticket.planned_change_ids) - known_change_ids

            if unknown_change_ids:
                errors.append(
                    f"Ticket {ticket.id} references unknown "
                    "planned changes: "
                    f"{sorted(unknown_change_ids)}."
                )

        return errors

    def _validate_initiative_references(
        self,
        plan: ScopedModernizationPlan,
        batch: DraftTicketBatch,
    ) -> list[str]:
        """Validate initiative traceability for every ticket."""
        errors: list[str] = []

        changes_by_id = {change.id: change for change in plan.changes}

        for ticket in batch.tickets:
            expected_initiative_ids = {
                initiative_id
                for change_id in ticket.planned_change_ids
                if change_id in changes_by_id
                for initiative_id in (changes_by_id[change_id].initiative_ids)
            }

            actual_initiative_ids = set(ticket.initiative_ids)

            missing_initiative_ids = expected_initiative_ids - actual_initiative_ids

            unexpected_initiative_ids = actual_initiative_ids - expected_initiative_ids

            if missing_initiative_ids:
                errors.append(
                    f"Ticket {ticket.id} is missing required "
                    "initiative references: "
                    f"{sorted(missing_initiative_ids)}."
                )

            if unexpected_initiative_ids:
                errors.append(
                    f"Ticket {ticket.id} references unrelated "
                    "initiatives: "
                    f"{sorted(unexpected_initiative_ids)}."
                )

        return errors

    def _validate_candidate_components(
        self,
        request: ModernizationRequest,
        scope: ResolvedScope,
        batch: DraftTicketBatch,
    ) -> list[str]:
        """Validate candidate components against permitted scope."""
        errors: list[str] = []

        allowed_paths = set(scope.investigation_paths(request.allow_supporting_changes))

        for ticket in batch.tickets:
            candidate_paths = set(ticket.candidate_components)

            unknown_paths = candidate_paths - allowed_paths

            if unknown_paths:
                errors.append(
                    f"Ticket {ticket.id} references candidate "
                    "components outside the permitted scope: "
                    f"{sorted(unknown_paths)}."
                )

            if len(ticket.candidate_components) != len(candidate_paths):
                errors.append(f"Ticket {ticket.id} contains duplicate candidate components.")

        return errors

    def _validate_dependencies(
        self,
        plan: ScopedModernizationPlan,
        batch: DraftTicketBatch,
    ) -> list[str]:
        """Ensure ticket dependencies preserve planned change ordering."""
        errors: list[str] = []

        changes_by_id = {change.id: change for change in plan.changes}

        tickets_by_change: dict[str, set[str]] = {}

        for ticket in batch.tickets:
            for change_id in ticket.planned_change_ids:
                tickets_by_change.setdefault(
                    change_id,
                    set(),
                ).add(ticket.id)

        ticket_dependency_graph = {ticket.id: set(ticket.dependencies) for ticket in batch.tickets}

        for ticket in batch.tickets:
            transitive_dependencies = self._get_transitive_dependencies(
                ticket_id=ticket.id,
                dependency_graph=ticket_dependency_graph,
            )

            for change_id in ticket.planned_change_ids:
                change = changes_by_id.get(change_id)

                if change is None:
                    continue

                for prerequisite_id in change.dependencies:
                    prerequisite_tickets = tickets_by_change.get(
                        prerequisite_id,
                        set(),
                    )

                    required_tickets = prerequisite_tickets - {ticket.id}

                    missing_dependencies = required_tickets - transitive_dependencies

                    if missing_dependencies:
                        errors.append(
                            f"Ticket {ticket.id} implements "
                            f"planned change {change_id} but "
                            "does not depend on all tickets "
                            "for prerequisite change "
                            f"{prerequisite_id}: "
                            f"{sorted(missing_dependencies)}."
                        )

        return errors

    def _get_transitive_dependencies(
        self,
        ticket_id: str,
        dependency_graph: dict[str, set[str]],
    ) -> set[str]:
        """Return direct and indirect ticket dependencies."""
        visited: set[str] = set()

        pending = list(dependency_graph.get(ticket_id, set()))

        while pending:
            dependency_id = pending.pop()

            if dependency_id in visited:
                continue

            visited.add(dependency_id)

            pending.extend(
                dependency_graph.get(
                    dependency_id,
                    set(),
                )
            )

        return visited

    def _validate_content(
        self,
        batch: DraftTicketBatch,
    ) -> list[str]:
        """Validate meaningful batch and ticket content."""
        errors: list[str] = []

        batch_fields = {
            "title": batch.title,
            "summary": batch.summary,
            "objective": batch.objective,
        }

        for field_name, value in batch_fields.items():
            if not value.strip():
                errors.append(f"Draft ticket batch contains an empty {field_name}.")

        for ticket in batch.tickets:
            ticket_fields = {
                "id": ticket.id,
                "title": ticket.title,
                "objective": ticket.objective,
                "rationale": ticket.rationale,
                "expected_outcome": ticket.expected_outcome,
            }

            for field_name, value in ticket_fields.items():
                if not value.strip():
                    errors.append(f"Ticket {ticket.id!r} contains an empty {field_name}.")

            if not any(question.strip() for question in ticket.investigation_questions):
                errors.append(f"Ticket {ticket.id} has no meaningful investigation questions.")

            if any(not question.strip() for question in ticket.investigation_questions):
                errors.append(f"Ticket {ticket.id} contains blank investigation questions.")

            if all(investigation_barrier([q]) for q in ticket.investigation_questions):
                errors.append(
                    f"Ticket {ticket.id} needs a repository-answerable question. "
                    "Move external checks and target decisions to prerequisites or risks."
                )

            normalized_questions = [
                question.strip().casefold() for question in ticket.investigation_questions
            ]

            if len(normalized_questions) != len(set(normalized_questions)):
                errors.append(f"Ticket {ticket.id} contains duplicate investigation questions.")

            if not any(evidence.strip() for evidence in ticket.evidence):
                errors.append(f"Ticket {ticket.id} has no meaningful supporting evidence.")

        return errors
