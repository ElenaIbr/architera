"""Structured results from deterministic codebase tools."""

from pydantic import BaseModel


class FileListResult(BaseModel):
    """Result of repository file discovery."""

    paths: list[str]
    truncated: bool


class ReadResult(BaseModel):
    """Result of reading a bounded source line range."""

    path: str
    start_line: int
    end_line: int
    total_lines: int
    content: str
    truncated: bool


class SearchMatch(BaseModel):
    """A textual match within an accessible repository file."""

    path: str
    line_number: int
    text: str
    truncated: bool


class SearchResult(BaseModel):
    """Result of a bounded repository text search."""

    query: str
    matches: list[SearchMatch]
    scanned_files: int
    skipped_files: int
    truncated: bool
