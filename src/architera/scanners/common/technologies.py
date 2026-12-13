"""Rule-based detection of repository technologies."""

from fnmatch import fnmatchcase
from importlib.resources import files
from pathlib import PurePosixPath

import yaml

from architera.models.file import FileInventoryEntry
from architera.models.technology import (
    DetectedTechnology,
    TechnologyRule,
    TechnologyRules,
)


def load_technology_rules() -> TechnologyRules:
    """Load and validate bundled technology detection rules."""
    resource = files("architera.rules").joinpath("technologies.yaml")
    data = yaml.safe_load(resource.read_text(encoding="utf-8"))

    return TechnologyRules.model_validate(data)


def matches_rule(
    file: FileInventoryEntry,
    rule: TechnologyRule,
) -> bool:
    """Check whether a file matches a technology detection rule."""
    filename = PurePosixPath(file.path).name

    if filename in rule.filenames:
        return True

    return any(fnmatchcase(file.path, pattern) for pattern in rule.path_patterns)


def detect_technologies(
    inventory: list[FileInventoryEntry],
) -> list[DetectedTechnology]:
    """Detect repository technologies and collect supporting evidence."""
    rules = load_technology_rules()
    detected: list[DetectedTechnology] = []

    for rule in rules.technologies:
        evidence = sorted({file.path for file in inventory if matches_rule(file, rule)})

        if evidence:
            detected.append(
                DetectedTechnology(
                    name=rule.name,
                    category=rule.category,
                    evidence=evidence,
                )
            )

    return detected
