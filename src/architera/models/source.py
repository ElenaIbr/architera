"""Local syntax evidence, without source snippets or initializer values."""

from typing import Literal

from pydantic import BaseModel


class SourceFact(BaseModel):
    """One syntactic observation with one-based inclusive lines."""

    kind: Literal[
        "package",
        "import",
        "class",
        "interface",
        "object",
        "companion",
        "enum",
        "record",
        "base",
        "implements",
        "parameter",
        "property",
        "field",
        "static_field",
        "global",
        "annotation",
        "constructor_annotation",
        "new",
        "call",
        "method_call",
        "receiver",
        "type",
    ]
    name: str
    line: int
    end_line: int
    owner: str | None = None
    type_name: str | None = None
    alias: str | None = None
    argument_to: str | None = None
