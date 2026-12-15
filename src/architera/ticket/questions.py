"""Recognize explicit requests beyond the repository-only tools."""

import re
from collections.abc import Iterable

_EXTERNAL = re.compile(
    r"breaking changes (?:between|from|in the target)|"
    r"(?:official|external|upstream) (?:documentation|release notes|compatibility matrix)|"
    r"(?:undefined|unspecified|unknown|undecided|missing) target (?:version|sdk)|"
    r"no (?:approved |specific )?target version|target version (?:has )?not been (?:defined|set)|"
    r"target version (?:is )?(?:not (?:defined|specified|selected)|unknown|unspecified)|"
    r"(?:which|what) (?:target )?version should (?:we|be)|"
    r"external (?:verification|research)|requires? (?:a |an )?(?:human|technical) decision",
    re.I,
)
_SCOPE = re.compile(
    r"outside (?:the )?(?:permitted |resolved |allowed |current )?scope|out[ -]of[ -]scope|"
    r"insufficient scope|scope (?:expansion|restriction)|"
    r"not in (?:the )?(?:resolved |allowed )?scope",
    re.I,
)


def investigation_barrier(texts: Iterable[str]) -> str | None:
    for text in texts:
        if _SCOPE.search(text):
            return "Required evidence is outside the permitted scope. Review scope boundaries."
        if _EXTERNAL.search(text):
            return "External verification or a target decision is required before proceeding."
    return None
