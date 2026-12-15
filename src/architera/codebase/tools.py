"""Deterministic read-only tools for codebase investigation."""

from pathlib import PurePosixPath

from architera.codebase.access import RepositoryAccess
from architera.codebase.models import (
    FileListResult,
    ReadResult,
    SearchMatch,
    SearchResult,
)
from architera.codebase.policy import (
    CodebaseAccessError,
    is_safe_relative_path,
)


class CodebaseTools:
    """Provide bounded repository exploration operations."""

    def __init__(self, access: RepositoryAccess) -> None:
        self.access = access

    def list_files(
        self,
        prefix: str = "",
        pattern: str = "",
    ) -> FileListResult:
        """List permitted paths using prefix and literal filtering."""
        paths = self._select_paths(
            prefix=prefix,
            pattern=pattern,
        )

        limit = self.access.policy.max_list_results

        return FileListResult(
            paths=paths[:limit],
            truncated=len(paths) > limit,
        )

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> ReadResult:
        """Read a bounded, one-based inclusive line range."""
        if start_line < 1:
            raise ValueError("Start line must be positive.")

        if end_line is not None and end_line < start_line:
            raise ValueError("End line must not precede start line.")

        policy = self.access.policy
        text = self.access.read_text(path)
        lines = text.splitlines()

        if not lines:
            if start_line != 1:
                raise ValueError("Start line exceeds file length.")

            return ReadResult(
                path=path,
                start_line=1,
                end_line=0,
                total_lines=0,
                content="",
                truncated=False,
            )

        if start_line > len(lines):
            raise ValueError("Start line exceeds file length.")

        requested_end = end_line if end_line is not None else len(lines)

        actual_end = min(
            requested_end,
            len(lines),
            start_line + policy.max_read_lines - 1,
        )

        selected_lines = lines[start_line - 1 : actual_end]

        truncated = actual_end < min(requested_end, len(lines)) or any(
            len(line) > policy.max_line_chars for line in selected_lines
        )

        content = "\n".join(line[: policy.max_line_chars] for line in selected_lines)

        return ReadResult(
            path=path,
            start_line=start_line,
            end_line=actual_end,
            total_lines=len(lines),
            content=content,
            truncated=truncated,
        )

    def search_code(
        self,
        query: str,
        prefix: str = "",
        file_pattern: str = "",
        case_sensitive: bool = True,
    ) -> SearchResult:
        """Search permitted source files using literal matching."""
        self.access.require_source_access()

        if not query.strip() or len(query) > 256:
            raise ValueError("Search query must contain 1 to 256 characters.")

        if "\n" in query or "\r" in query:
            raise ValueError("Search query must be a single line.")

        policy = self.access.policy

        paths = self._select_paths(
            prefix=prefix,
            pattern=file_pattern,
        )

        needle = query if case_sensitive else query.casefold()

        matches: list[SearchMatch] = []
        scanned_files = 0
        skipped_files = 0

        truncated = len(paths) > policy.max_search_files

        for path in paths[: policy.max_search_files]:
            try:
                content = self.access.read_text(path)
            except CodebaseAccessError:
                skipped_files += 1
                continue

            scanned_files += 1

            for line_number, line in enumerate(content.splitlines(), start=1):
                haystack = line if case_sensitive else line.casefold()

                if needle not in haystack:
                    continue

                if len(matches) >= policy.max_search_results:
                    truncated = True

                    return SearchResult(
                        query=query,
                        matches=matches,
                        scanned_files=scanned_files,
                        skipped_files=skipped_files,
                        truncated=truncated,
                    )

                matches.append(
                    SearchMatch(
                        path=path,
                        line_number=line_number,
                        text=line[: policy.max_line_chars],
                        truncated=(len(line) > policy.max_line_chars),
                    )
                )

        return SearchResult(
            query=query,
            matches=matches,
            scanned_files=scanned_files,
            skipped_files=skipped_files,
            truncated=truncated,
        )

    def find_references(
        self,
        symbol: str,
        prefix: str = "",
    ) -> SearchResult:
        """Find textual symbol occurrences, not semantic references."""
        if not symbol.isidentifier():
            raise ValueError("Expected a valid identifier.")

        return self.search_code(
            query=symbol,
            prefix=prefix,
            case_sensitive=True,
        )

    def _select_paths(
        self,
        prefix: str,
        pattern: str,
    ) -> list[str]:
        """Filter the immutable repository file allowlist."""
        if prefix and not is_safe_relative_path(prefix):
            raise CodebaseAccessError("Invalid repository prefix.")

        prefix_path = PurePosixPath(prefix) if prefix else None

        normalized_pattern = pattern.casefold()

        return [
            path
            for path in self.access.allowed_paths
            if (
                prefix_path is None
                or PurePosixPath(path) == prefix_path
                or prefix_path in PurePosixPath(path).parents
            )
            and normalized_pattern in path.casefold()
        ]
