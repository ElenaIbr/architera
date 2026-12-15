"""Evidence collected during repository investigation."""

from pydantic import BaseModel, Field


class CodeEvidence(BaseModel):
    """A source line range observed through a codebase tool."""

    id: str
    path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    content: str
    truncated: bool


class InvestigationFinding(BaseModel):
    """A technical finding supported by collected evidence."""

    description: str = Field(min_length=1)
    relevance: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)
