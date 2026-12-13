"""Language detection and aggregated repository language statistics."""

from pathlib import Path

from pygments.lexers import get_lexer_for_filename
from pygments.util import ClassNotFound

from architera.models.file import FileInventoryEntry
from architera.models.language import LanguageStatistics


def detect_language(path: Path) -> str | None:
    """Detect a file's language using its filename and extension.

    Returns None if no matching language is found.
    """
    try:
        lexer = get_lexer_for_filename(path.name)
        return lexer.name
    except ClassNotFound:
        return None


def collect_language_statistics(
    files: list[FileInventoryEntry],
) -> list[LanguageStatistics]:
    """Aggregate file count, line count, and size by detected language."""
    statistics: dict[str, LanguageStatistics] = {}

    for file in files:
        if file.language is None:
            continue

        if file.language not in statistics:
            statistics[file.language] = LanguageStatistics(
                language=file.language,
                file_count=0,
                line_count=0,
                size_bytes=0,
            )

        entry = statistics[file.language]
        entry.file_count += 1
        entry.line_count += file.line_count or 0
        entry.size_bytes += file.size_bytes

    return sorted(
        statistics.values(),
        key=lambda entry: (-entry.file_count, entry.language),
    )
