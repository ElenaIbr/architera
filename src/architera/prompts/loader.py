"""Load reusable language model prompt templates."""

from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=32)
def load_prompt(name: str) -> str:
    """Load and cache a bundled Markdown prompt."""
    resource = files("architera.prompts").joinpath(f"{name}.md")

    content = resource.read_text(encoding="utf-8").strip()

    if not content:
        raise ValueError(f"Prompt is empty: {name}")

    if name in {"architecture", "roadmap", "scope", "scoped_plan", "decomposition"}:
        content += "\n\n" + load_prompt("repository_evidence")

    return content
