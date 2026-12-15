"""User-defined constraints for a modernization iteration."""

from pydantic import BaseModel, Field, field_validator


class ModernizationRequest(BaseModel):
    """Defines the requested focus and iteration constraints."""

    focus: str | None = Field(
        default=None,
        description="Feature, module or functional area to modernize.",
    )

    goal: str | None = Field(
        default=None,
        description="Specific modernization outcome requested by the user.",
    )

    max_tickets: int = Field(
        default=5,
        ge=1,
        description="Maximum number of tickets in the current iteration.",
    )

    allow_supporting_changes: bool = Field(
        default=True,
        description=(
            "Allow necessary changes outside the primary scope "
            "when required to achieve the modernization goal."
        ),
    )

    @field_validator("focus", "goal")
    @classmethod
    def normalize_optional_text(
        cls,
        value: str | None,
    ) -> str | None:
        """Normalize optional user-provided text."""
        if value is None:
            return None

        return value.strip() or None
