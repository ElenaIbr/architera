"""Shared loader for bundled YAML detection rules."""

from functools import lru_cache
from importlib.resources import files

import yaml
from pydantic import BaseModel


@lru_cache(maxsize=32)
def load_rules[T: BaseModel](
    resource_path: str,
    model: type[T],
) -> T:
    """Load, validate, and cache a bundled YAML configuration."""
    resource = files("architera.rules").joinpath(resource_path)
    data = yaml.safe_load(resource.read_text(encoding="utf-8"))

    return model.model_validate(data)
