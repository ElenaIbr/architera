"""Data models for resolved modernization scopes."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class ScopeComponent(BaseModel):
    """Represents a repository component relevant to modernization."""

    path: str = Field(
        min_length=1,
        description="Repository-relative path to the component.",
    )

    component_type: Literal[
        "file",
        "directory",
        "module",
    ]

    description: str = Field(
        min_length=1,
        description="Responsibility of the component.",
    )

    rationale: str = Field(
        min_length=1,
        description="Reason for including the component in the scope.",
    )

    evidence: list[str] = Field(
        description="Repository evidence supporting the inclusion.",
        min_length=1,
    )


class ResolvedScope(BaseModel):
    """Defines the boundaries of a modernization iteration."""

    name: str = Field(
        min_length=1,
        description="Name of the resolved modernization scope.",
    )

    summary: str = Field(
        min_length=1,
        description="Overview of the functionality and its boundaries.",
    )

    status: Literal[
        "resolved",
        "partially_resolved",
        "unresolved",
    ]

    primary_scope: list[ScopeComponent] = Field(
        description="Components directly related to the requested focus.",
    )

    supporting_scope: list[ScopeComponent] = Field(
        description="Related components potentially requiring changes.",
    )

    investigation_files: list[str] = Field(
        default_factory=list,
        max_length=30,
        description="Additional existing files for read-only context, never modification targets.",
    )

    out_of_scope: list[str] = Field(
        description="Explicitly excluded functionality or changes.",
    )

    constraints: list[str] = Field(
        description="Technical and architectural constraints.",
    )

    limitations: list[str] = Field(
        description="Limitations of the scope investigation.",
    )

    def modification_paths(self, allow_supporting_changes: bool) -> tuple[str, ...]:
        components = self.primary_scope + (
            self.supporting_scope if allow_supporting_changes else []
        )
        return tuple(component.path for component in components)

    def investigation_paths(self, allow_supporting_changes: bool) -> tuple[str, ...]:
        return self.modification_paths(allow_supporting_changes) + tuple(self.investigation_files)

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        """Validate scope boundaries and component uniqueness."""
        primary_paths = [component.path for component in self.primary_scope]

        supporting_paths = [component.path for component in self.supporting_scope]

        if len(primary_paths) != len(set(primary_paths)):
            raise ValueError("Duplicate primary scope components.")

        if len(supporting_paths) != len(set(supporting_paths)):
            raise ValueError("Duplicate supporting scope components.")

        overlapping_paths = set(primary_paths) & set(supporting_paths)

        if overlapping_paths:
            raise ValueError(
                "Components cannot belong to both primary and "
                f"supporting scopes: {sorted(overlapping_paths)}"
            )

        if self.status == "resolved" and not self.primary_scope:
            raise ValueError("A resolved scope must contain primary components.")

        return self
