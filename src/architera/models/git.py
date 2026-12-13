"""Data models for Git repository metadata."""

from pydantic import BaseModel


class GitMetadata(BaseModel):
    """Represents the Git state of a repository at scanning time.

    Provides version information for tracking repository changes
    and associating analysis results with specific revisions.
    """

    branch: str | None = None
    commit_sha: str | None = None
    is_dirty: bool
