"""Deterministic validation of resolved modernization scopes."""

from pathlib import PurePosixPath

from architera.codebase.policy import AccessPolicy
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import (
    ResolvedScope,
    ScopeComponent,
)
from architera.models.snapshot import RepositorySnapshot


class ScopeValidator:
    """Validate resolved scopes against repository evidence."""

    def validate(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        scope: ResolvedScope,
    ) -> list[str]:
        """Return deterministic scope validation errors."""
        errors: list[str] = []

        known_files = {file.path for file in snapshot.files}

        known_directories = self._get_known_directories(known_files)

        for component in scope.primary_scope + scope.supporting_scope:
            errors.extend(
                self._validate_component(
                    component=component,
                    known_files=known_files,
                    known_directories=known_directories,
                )
            )

        policy = AccessPolicy()
        targets = set(scope.modification_paths(request.allow_supporting_changes))
        for path in scope.investigation_files:
            if path not in known_files or not policy.permits_path(path):
                errors.append(f"Invalid read-only investigation file: {path!r}.")
            elif path in targets or any(
                str(parent) in targets for parent in PurePosixPath(path).parents
            ):
                errors.append(f"Read-only file overlaps modification scope: {path!r}.")
        errors.extend(self._validate_scope_overlap(scope))

        if not request.allow_supporting_changes and scope.supporting_scope:
            errors.append("Supporting components are not allowed by the modernization request.")

        if scope.status == "partially_resolved" and not scope.primary_scope:
            errors.append("A partially resolved scope must contain at least one primary component.")

        if scope.status != "resolved" and not scope.limitations:
            errors.append("An incomplete scope must describe its investigation limitations.")

        return errors

    def _get_known_directories(
        self,
        known_files: set[str],
    ) -> set[str]:
        """Derive known directories from the file inventory."""
        directories: set[str] = set()

        for path in known_files:
            for parent in PurePosixPath(path).parents:
                if parent != PurePosixPath("."):
                    directories.add(parent.as_posix())

        return directories

    def _validate_component(
        self,
        component: ScopeComponent,
        known_files: set[str],
        known_directories: set[str],
    ) -> list[str]:
        """Validate a component path and its declared type."""
        errors: list[str] = []

        path = component.path

        if not AccessPolicy().permits_path(path):
            errors.append(f"Invalid repository-relative path: {path!r}.")

            return errors

        if component.component_type == "file":
            if path not in known_files:
                errors.append(f"Unknown repository file: {path!r}.")

        elif (
            component.component_type
            in {
                "directory",
                "module",
            }
            and path not in known_directories
        ):
            errors.append(f"Unknown repository directory: {path!r}.")

        if not component.description.strip():
            errors.append(f"Component {path!r} has an empty description.")

        if not component.rationale.strip():
            errors.append(f"Component {path!r} has an empty rationale.")

        if not any(evidence.strip() for evidence in component.evidence):
            errors.append(f"Component {path!r} has no meaningful evidence.")

        return errors

    def _validate_scope_overlap(
        self,
        scope: ResolvedScope,
    ) -> list[str]:
        """Detect overlapping primary and supporting components."""
        errors: list[str] = []

        for primary in scope.primary_scope:
            for supporting in scope.supporting_scope:
                if self._components_overlap(
                    primary,
                    supporting,
                ):
                    errors.append(
                        "Primary and supporting scope components "
                        f"overlap: {primary.path!r} and "
                        f"{supporting.path!r}."
                    )

        return errors

    def _components_overlap(
        self,
        first: ScopeComponent,
        second: ScopeComponent,
    ) -> bool:
        """Determine whether two scope components overlap."""
        first_path = PurePosixPath(first.path)
        second_path = PurePosixPath(second.path)

        if first_path == second_path:
            return True

        if (
            first.component_type
            in {
                "directory",
                "module",
            }
            and first_path in second_path.parents
        ):
            return True

        return bool(
            second.component_type in {"directory", "module"} and second_path in first_path.parents
        )
