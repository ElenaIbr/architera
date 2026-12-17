"""Deterministic validation of scoped modernization plans."""

from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap


class PlanValidator:
    """Validate scoped plans against modernization constraints.

    Validation is independent of the strategic modernization workflow.
    Roadmap references are validated only against supplied strategic data.
    """

    def validate(
        self,
        request: ModernizationRequest,
        scope: ResolvedScope,
        roadmap: ModernizationRoadmap | None,
        plan: ScopedModernizationPlan,
    ) -> list[str]:
        """Return deterministic plan validation errors."""

        errors: list[str] = []

        errors.extend(
            self._validate_scope_status(
                scope=scope,
                plan=plan,
            )
        )

        errors.extend(
            self._validate_target_components(
                request=request,
                scope=scope,
                plan=plan,
            )
        )

        errors.extend(
            self.validate_initiatives(
                roadmap=roadmap,
                plan=plan,
            )
        )

        errors.extend(self._validate_content(plan))

        return errors

    def _validate_scope_status(
        self,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
    ) -> list[str]:
        """Reject actionable plans for unresolved scopes."""

        if scope.status == "unresolved":
            return (
                ["An unresolved scope cannot contain actionable modernization changes."]
                if plan.changes
                else []
            )

        if not plan.changes and not any(
            item.strip() for item in plan.deferred_changes + plan.risks
        ):
            return ["Explain the absence of feasible work in deferred_changes or risks."]

        return []

    def _validate_target_components(
        self,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
    ) -> list[str]:
        """Ensure planned changes respect resolved scope boundaries."""

        errors: list[str] = []

        # Only components explicitly permitted for modification
        # may appear as targets of planned changes.
        allowed_paths = set(scope.modification_paths(request.allow_supporting_changes))

        for change in plan.changes:
            unknown_components = set(change.target_components) - allowed_paths

            if unknown_components:
                errors.append(
                    f"Change {change.id} targets components "
                    "outside the permitted scope: "
                    f"{sorted(unknown_components)}."
                )

            if len(change.target_components) != len(set(change.target_components)):
                errors.append(f"Change {change.id} contains duplicate target components.")

        return errors

    @staticmethod
    def validate_initiatives(
        roadmap: ModernizationRoadmap | None,
        plan: ScopedModernizationPlan,
    ) -> list[str]:
        """Validate references to optional strategic initiatives."""

        errors: list[str] = []

        # A scoped plan does not require a global roadmap.
        # Without a supplied roadmap, no initiative IDs are valid.
        known_ids = (
            {initiative.id for phase in roadmap.phases for initiative in phase.initiatives}
            if roadmap is not None
            else set()
        )

        for change in plan.changes:
            referenced_ids = set(change.initiative_ids)

            if roadmap is None and referenced_ids:
                errors.append(
                    f"Change {change.id} references roadmap initiatives "
                    "but no modernization roadmap was provided."
                )

            elif unknown_ids := referenced_ids - known_ids:
                errors.append(
                    f"Change {change.id} references unknown "
                    f"roadmap initiatives: {sorted(unknown_ids)}."
                )

            if len(change.initiative_ids) != len(referenced_ids):
                errors.append(f"Change {change.id} contains duplicate initiative references.")

        return errors

    def _validate_content(
        self,
        plan: ScopedModernizationPlan,
    ) -> list[str]:
        """Validate required plan and change descriptions."""

        errors: list[str] = []

        plan_fields = {
            "title": plan.title,
            "summary": plan.summary,
            "objective": plan.objective,
        }

        for field_name, value in plan_fields.items():
            if not value.strip():
                errors.append(f"Plan contains an empty {field_name}.")

        if plan.changes and not any(criterion.strip() for criterion in plan.success_criteria):
            errors.append("An actionable plan must contain meaningful success criteria.")

        for change in plan.changes:
            change_fields = {
                "id": change.id,
                "title": change.title,
                "description": change.description,
                "rationale": change.rationale,
                "expected_outcome": change.expected_outcome,
            }

            for field_name, value in change_fields.items():
                if not value.strip():
                    errors.append(f"Change {change.id!r} contains an empty {field_name}.")

            if not any(evidence.strip() for evidence in change.evidence):
                errors.append(f"Change {change.id} has no meaningful supporting evidence.")

        return errors
