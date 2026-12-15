"""Deterministic discovery of modernization scope candidates."""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from architera.codebase.policy import AccessPolicy
from architera.models.snapshot import RepositorySnapshot


@dataclass(frozen=True)
class ScopeCandidate:
    """Represents a potentially relevant repository component."""

    path: str
    score: int
    matched_terms: tuple[str, ...]


def tokenize(value: str) -> set[str]:
    """Normalize identifiers, paths and natural-language terms."""
    value = re.sub(
        r"([A-Z]+)([A-Z][a-z])",
        r"\1 \2",
        value,
    )

    value = re.sub(
        r"([a-z0-9])([A-Z])",
        r"\1 \2",
        value,
    )

    tokens = re.findall(
        r"[^\W_]+",
        value.casefold(),
    )

    return set(tokens)


def normalize(value: str) -> str:
    """Normalize a string for compact identifier matching."""
    return re.sub(
        r"[\W_]+",
        "",
        value.casefold(),
    )


class CandidateDiscovery:
    """Find repository components relevant to a modernization focus."""

    def discover(
        self,
        snapshot: RepositorySnapshot,
        focus: str,
        max_candidates: int = 100,
    ) -> list[ScopeCandidate]:
        """Return ranked candidates based on repository metadata."""
        if max_candidates < 1:
            raise ValueError("Maximum candidates must be positive.")

        focus = focus.strip()

        if not focus:
            return []

        focus_tokens = tokenize(focus)
        normalized_focus = normalize(focus)

        if not focus_tokens or not normalized_focus:
            return []

        candidates: list[ScopeCandidate] = []

        policy = AccessPolicy()
        for file in snapshot.files:
            if not policy.permits_path(file.path):
                continue
            candidate = self._score_path(
                path=file.path,
                focus_tokens=focus_tokens,
                normalized_focus=normalized_focus,
            )

            if candidate is not None:
                candidates.append(candidate)

        candidates.sort(
            key=lambda candidate: (
                -candidate.score,
                candidate.path,
            )
        )

        return candidates[:max_candidates]

    def _score_path(
        self,
        path: str,
        focus_tokens: set[str],
        normalized_focus: str,
    ) -> ScopeCandidate | None:
        """Calculate relevance using path and identifier matching."""
        path_tokens = tokenize(path)
        normalized_path = normalize(path)

        matched_terms = focus_tokens & path_tokens

        compact_match = normalized_focus in normalized_path

        if not matched_terms and not compact_match:
            return None

        score = 0

        if compact_match:
            score += 100

        if focus_tokens.issubset(path_tokens):
            score += 50

        score += len(matched_terms) * 10

        return ScopeCandidate(
            path=path,
            score=score,
            matched_terms=tuple(sorted(matched_terms)),
        )


def supporting_candidates(
    snapshot: RepositorySnapshot, focus: str, candidates: list[ScopeCandidate], limit: int
) -> list[str]:
    """Suggest existing build inputs and application entry points without granting access."""
    android = snapshot.android
    if not android:
        return []
    terms = tokenize(focus)
    build = bool(
        terms
        & {
            "build",
            "gradle",
            "agp",
            "jvm",
            "sdk",
            "toolchain",
            "dependencies",
            "dependency",
            "kotlin",
        }
    )
    matches = [PurePosixPath(item.path) for item in candidates]
    parents = {str(parent) for path in matches for parent in path.parents}
    related = {m.path for m in android.modules if m.path in parents and m.path != "."}
    config = android.configuration
    inputs = set(config.evidence + config.version_catalog_files)
    policy = AccessPolicy()
    ranked = []
    for file in snapshot.files:
        path = PurePosixPath(file.path)
        if not policy.permits_path(file.path):
            continue
        if build and path.name in {
            "gradle-wrapper.properties",
            "settings.gradle",
            "settings.gradle.kts",
        }:
            rank = 0
        elif build and file.path in inputs:
            rank = 1
        elif build or any(str(parent) in related for parent in path.parents):
            if path.name == "AndroidManifest.xml":
                rank = 2
            elif path.suffix in {".kt", ".java"} and path.stem.endswith(("Application", "App")):
                rank = 3
            else:
                continue
        else:
            continue
        ranked.append((rank, file.path))
    return [path for _, path in sorted(ranked)[:limit]]
