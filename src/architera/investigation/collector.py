"""Deterministic collection of observed source evidence."""

from architera.codebase.models import (
    ReadResult,
    SearchResult,
)
from architera.models.investigation.evidence import CodeEvidence


class EvidenceCollector:
    """Assign stable identifiers to actual tool observations."""

    def __init__(self) -> None:
        self._evidence: list[CodeEvidence] = []

    @property
    def evidence(self) -> list[CodeEvidence]:
        return list(self._evidence)

    def checkpoint(self) -> int:
        """Return the current evidence collection position."""
        return len(self._evidence)

    def rollback(self, checkpoint: int) -> None:
        """Discard evidence not delivered to the model."""
        del self._evidence[checkpoint:]

    def record_read(
        self,
        result: ReadResult,
    ) -> list[CodeEvidence]:
        if not result.content.strip():
            return []

        return [
            self._record(
                path=result.path,
                start_line=result.start_line,
                end_line=result.end_line,
                content=result.content,
                truncated=result.truncated,
            )
        ]

    def record_search(
        self,
        result: SearchResult,
    ) -> list[CodeEvidence]:
        return [
            self._record(
                path=match.path,
                start_line=match.line_number,
                end_line=match.line_number,
                content=match.text,
                truncated=match.truncated,
            )
            for match in result.matches
            if match.text.strip()
        ]

    def _record(
        self,
        path: str,
        start_line: int,
        end_line: int,
        content: str,
        truncated: bool,
    ) -> CodeEvidence:
        for existing in self._evidence:
            if (
                existing.path == path
                and existing.start_line == start_line
                and existing.end_line == end_line
                and existing.content == content
                and existing.truncated == truncated
            ):
                return existing

        evidence = CodeEvidence(
            id=f"EV-{len(self._evidence) + 1:04d}",
            path=path,
            start_line=start_line,
            end_line=end_line,
            content=content,
            truncated=truncated,
        )

        self._evidence.append(evidence)

        return evidence
