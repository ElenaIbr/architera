"""Deterministic quality validation of modernization tickets."""

from architera.models.evaluation.result import EvaluationIssue, EvaluationResult
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.batch import TicketBatch
from architera.models.ticket.ticket import ModernizationTicket

REQUIRED_TEXT_FIELDS = (
    "id",
    "title",
    "description",
)

REQUIRED_LIST_FIELDS = (
    "scope",
    "implementation_steps",
    "deliverables",
    "acceptance_criteria",
    "testing_requirements",
    "evidence",
)


class DeterministicValidator:
    """Validate generated tickets using deterministic rules."""

    def validate(
        self,
        snapshot: RepositorySnapshot,
        batch: TicketBatch,
    ) -> EvaluationResult:
        """Validate ticket completeness and repository references."""
        known_paths = {file.path for file in snapshot.files}

        issues: list[EvaluationIssue] = []

        for ticket in batch.tickets:
            issues.extend(self._validate_required_fields(ticket))

            issues.extend(
                self._validate_affected_files(
                    ticket,
                    known_paths,
                )
            )

        return EvaluationResult(
            initiative_id=batch.initiative_id,
            summary="Deterministic ticket validation completed.",
            issues=issues,
            strengths=[],
            limitations=[
                "Semantic correctness and technical feasibility require additional evaluation."
            ],
        )

    def _validate_required_fields(
        self,
        ticket: ModernizationTicket,
    ) -> list[EvaluationIssue]:
        """Check required ticket content for missing values."""
        issues: list[EvaluationIssue] = []

        for field_name in REQUIRED_TEXT_FIELDS:
            value = getattr(ticket, field_name)

            if not value.strip():
                issues.append(
                    self._create_missing_field_issue(
                        ticket.id,
                        field_name,
                    )
                )

        for field_name in REQUIRED_LIST_FIELDS:
            values = getattr(ticket, field_name)

            if not values or any(not value.strip() for value in values):
                issues.append(
                    self._create_missing_field_issue(
                        ticket.id,
                        field_name,
                    )
                )

        return issues

    def _validate_affected_files(
        self,
        ticket: ModernizationTicket,
        known_paths: set[str],
    ) -> list[EvaluationIssue]:
        """Check that referenced existing files occur in the snapshot."""
        issues: list[EvaluationIssue] = []

        unknown_paths = set(ticket.affected_files) - known_paths

        for path in sorted(unknown_paths):
            issues.append(
                EvaluationIssue(
                    ticket_id=ticket.id,
                    source="deterministic",
                    category="invalid_file_reference",
                    severity="error",
                    description=(
                        f"Referenced file is not present in the repository snapshot: {path}"
                    ),
                    recommendation=(
                        "Use a confirmed existing repository path "
                        "or describe proposed new files in deliverables."
                    ),
                    evidence=[path],
                )
            )

        return issues

    def _create_missing_field_issue(
        self,
        ticket_id: str,
        field_name: str,
    ) -> EvaluationIssue:
        """Create an issue for missing required ticket content."""
        return EvaluationIssue(
            ticket_id=ticket_id,
            source="deterministic",
            category="missing_required_content",
            severity="error",
            description=(f"Required field '{field_name}' contains missing or empty content."),
            recommendation=(f"Provide meaningful content for '{field_name}'."),
            evidence=[field_name],
        )
