"""Restricted LangChain tools for repository investigation."""

import json

from langchain_core.tools import BaseTool, tool

from architera.codebase.tools import CodebaseTools
from architera.investigation.collector import EvidenceCollector


def build_investigation_tools(
    codebase: CodebaseTools,
    collector: EvidenceCollector,
) -> list[BaseTool]:
    """Expose explicitly approved read-only operations."""

    @tool
    def list_files(
        prefix: str = "",
        pattern: str = "",
    ) -> str:
        """List permitted repository paths using literal filters."""
        result = codebase.list_files(
            prefix=prefix,
            pattern=pattern,
        )

        return result.model_dump_json()

    @tool
    def read_file(
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> str:
        """Read a permitted file and collect source evidence."""
        result = codebase.read_file(
            path=path,
            start_line=start_line,
            end_line=end_line,
        )

        evidence = collector.record_read(result)

        return json.dumps(
            {
                "path": result.path,
                "total_lines": result.total_lines,
                "truncated": result.truncated,
                "evidence": [item.model_dump() for item in evidence],
            },
            ensure_ascii=False,
        )

    @tool
    def search_code(
        query: str,
        prefix: str = "",
        file_pattern: str = "",
        case_sensitive: bool = True,
    ) -> str:
        """Find literal text in permitted repository files."""
        result = codebase.search_code(
            query=query,
            prefix=prefix,
            file_pattern=file_pattern,
            case_sensitive=case_sensitive,
        )

        evidence = collector.record_search(result)

        return json.dumps(
            {
                "scanned_files": result.scanned_files,
                "skipped_files": result.skipped_files,
                "truncated": result.truncated,
                "evidence": [item.model_dump() for item in evidence],
            },
            ensure_ascii=False,
        )

    @tool
    def find_references(
        symbol: str,
        prefix: str = "",
    ) -> str:
        """Find textual symbol occurrences, not semantic references."""
        result = codebase.find_references(
            symbol=symbol,
            prefix=prefix,
        )

        evidence = collector.record_search(result)

        return json.dumps(
            {
                "scanned_files": result.scanned_files,
                "skipped_files": result.skipped_files,
                "truncated": result.truncated,
                "evidence": [item.model_dump() for item in evidence],
            },
            ensure_ascii=False,
        )

    return [
        list_files,
        read_file,
        search_code,
        find_references,
    ]
