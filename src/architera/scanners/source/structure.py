"""Tree-sitter observations for Kotlin and Java. No Android or type resolution rules."""

import re
from functools import lru_cache
from time import monotonic

import tree_sitter_java
import tree_sitter_kotlin
from tree_sitter import Language, Node, Parser

from architera.models.source import SourceFact

MAX_FACTS = 256
MAX_NODES = 40_000
MAX_PARSE_SECONDS = 0.5
MAX_NAME_BYTES = 192
DECLARATIONS = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
    "record_declaration": "record",
    "object_declaration": "object",
    "companion_object": "companion",
}
TYPES = {
    "user_type",
    "nullable_type",
    "type_identifier",
    "scoped_type_identifier",
    "generic_type",
    "array_type",
    "integral_type",
    "floating_point_type",
    "boolean_type",
}
IDENTIFIER = re.compile(r"[\w$]+(?:\.[\w$]+)*")


@lru_cache(maxsize=2)
def _language(extension: str) -> Language:
    grammar = {".kt": tree_sitter_kotlin, ".java": tree_sitter_java}[extension]
    return Language(grammar.language())


def _child(node: Node, *kinds: str) -> Node | None:
    return next((child for child in node.named_children if child.type in kinds), None)


def _name(node: Node | None) -> str:
    """Only take identifier paths, never arguments, expressions or literal values."""
    if node is None or node.end_byte - node.start_byte > MAX_NAME_BYTES:
        return ""
    text = (node.text or b"").decode("utf-8").strip("\x60")
    return text if IDENTIFIER.fullmatch(text) else ""


def _type(node: Node | None) -> str:
    """Return the outer declared type. Type arguments are separate references."""
    if node is None:
        return ""
    if node.type in {"generic_type", "array_type", "nullable_type"}:
        node = _child(node, *TYPES)
    if node and node.type == "user_type":
        parts = [_name(part) for part in node.named_children if part.type == "identifier"]
        if parts and all(parts) and sum(map(len, parts)) <= MAX_NAME_BYTES:
            return ".".join(parts)
        return ""
    return _name(node)


def _argument_to(node: Node) -> str:
    """Identify nested construction syntax without evaluating the arguments."""
    parent = node.parent
    if not parent:
        return ""
    if (
        parent.type == "argument_list"
        and parent.parent
        and parent.parent.type == "object_creation_expression"
    ):
        return _type(parent.parent.child_by_field_name("type"))
    if parent.type == "value_argument" and parent.parent:
        outer = parent.parent.parent
        if outer and outer.type == "call_expression":
            return _name(outer.named_child(0))
    return ""


def parse_source(
    content: str, extension: str, limit: int = MAX_FACTS
) -> tuple[list[SourceFact], str]:
    """Recover usable declarations from partial trees and bound per-file effort."""
    data = content.encode("utf-8")
    deadline = monotonic() + MAX_PARSE_SECONDS
    tree = Parser(_language(extension)).parse(
        lambda offset, _: data[offset : offset + 8192],
        progress_callback=lambda *_: monotonic() >= deadline,
    )
    if tree is None:
        return [], "limited"
    facts: list[SourceFact] = []
    root = tree.root_node
    stack = [(root, None)]
    visited = 0
    while stack:
        node, owner = stack.pop()
        visited += 1
        if visited > MAX_NODES or len(facts) >= limit or monotonic() >= deadline:
            return facts, "limited"
        kind = node.type
        if "comment" in kind or "string" in kind or kind == "character_literal":
            continue
        owner = _observe(node, owner, facts, limit)
        if owner and len(owner) > MAX_NAME_BYTES:
            return facts, "limited"
        if kind in {
            "annotation",
            "marker_annotation",
            "package_header",
            "package_declaration",
            "import",
            "import_declaration",
        }:
            continue
        stack.extend((child, owner) for child in reversed(node.named_children))
    return facts, "partial" if root.has_error else "parsed"


def _observe(node: Node, owner: str | None, facts: list[SourceFact], limit: int) -> str | None:
    """Collect only syntax fields and return the lexical owner for child nodes."""

    def record(
        category: str,
        name: str,
        declared: str = "",
        alias: str = "",
    ) -> None:
        if name and len(facts) < limit:
            facts.append(
                SourceFact(
                    kind=category,
                    name=name,
                    owner=owner,
                    line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    type_name=declared or None,
                    alias=alias or None,
                    argument_to=(_argument_to(node) or None)
                    if category in {"new", "call"}
                    else None,
                )
            )

    kind = node.type
    parent = node.parent
    container = parent.type if parent else ""

    if kind in {"package_header", "package_declaration", "import", "import_declaration"}:
        path = _name(_child(node, "qualified_identifier", "scoped_identifier", "identifier"))
        if kind.startswith("package"):
            record("package", path)
        elif path:
            wildcard = any(c.type in {"*", "asterisk"} for c in node.children)
            alias = _name(_child(node, "identifier")) if kind == "import" else ""
            record("import", path + (".*" if wildcard else ""), alias=alias)
        return owner
    if kind in DECLARATIONS:
        category = DECLARATIONS[kind]
        if any(c.type == "interface" for c in node.children):
            category = "interface"
        elif _child(node, "enum_class_body"):
            category = "enum"
        name = _name(node.child_by_field_name("name"))
        if category == "companion":
            name = name or "Companion"
        record(category, name)
        owner = f"{owner}.{name}" if owner and name else name or None
    elif kind in {"annotation", "marker_annotation"}:
        name = _name(node.child_by_field_name("name"))
        target = _child(node, "constructor_invocation") or node
        name = name or _type(_child(target, "user_type"))
        annotated = parent.parent if parent and container == "modifiers" else parent
        ctor = annotated and annotated.type in {
            "primary_constructor",
            "secondary_constructor",
            "constructor_declaration",
        }
        record("constructor_annotation" if ctor else "annotation", name)
        return owner
    elif kind == "delegation_specifier":
        target = _child(node, "constructor_invocation", "explicit_delegation") or node
        record("base", _type(_child(target, "user_type")))
    elif kind == "superclass":
        record("base", _type(_child(node, *TYPES)))
    elif container == "type_list" and kind in TYPES:
        record("implements" if parent.parent.type == "super_interfaces" else "base", _type(node))
    elif kind == "class_parameter":
        name = _name(_child(node, "identifier"))
        declared = _type(_child(node, *TYPES))
        record("parameter", name, declared)
        if any(c.type in {"val", "var"} for c in node.children):
            record("property", name, declared)
    elif (
        kind in {"parameter", "formal_parameter"}
        and parent
        and parent.parent
        and (
            parent.parent.type
            in {"secondary_constructor", "constructor_declaration", "record_declaration"}
        )
    ):
        record(
            "parameter",
            _name(node.child_by_field_name("name") or _child(node, "identifier")),
            _type(node.child_by_field_name("type") or _child(node, *TYPES)),
        )
    elif kind == "property_declaration" and container in {
        "source_file",
        "class_body",
        "enum_class_body",
    }:
        variable = _child(node, "variable_declaration")
        if variable:
            record(
                "property" if owner else "global",
                _name(_child(variable, "identifier")),
                _type(_child(variable, *TYPES)),
            )
    elif kind == "variable_declarator" and container in {
        "field_declaration",
        "constant_declaration",
    }:
        modifiers = _child(parent, "modifiers")
        static = container == "constant_declaration" or (
            modifiers and any(c.type == "static" for c in modifiers.children)
        )
        record(
            "static_field" if static else "field",
            _name(node.child_by_field_name("name")),
            _type(parent.child_by_field_name("type")),
        )
    elif kind == "object_creation_expression":
        record("new", _type(node.child_by_field_name("type")))
    elif kind == "call_expression" and node.named_child_count:
        callee = _name(node.named_child(0))
        if callee and ("." not in callee or callee.rsplit(".", 1)[-1][0].isupper()):
            record("call", callee)
    elif kind in {"navigation_expression", "field_access", "method_invocation"}:
        receiver = (
            node.named_child(0)
            if kind == "navigation_expression"
            else node.child_by_field_name("object")
        )
        name = _name(receiver)
        if name and name not in {"this", "super"}:
            record("receiver", name)
        if kind == "method_invocation" and not receiver:
            method = _name(node.child_by_field_name("name"))
            record("method_call", method)
    elif kind in TYPES and container in {
        "type_projection",
        "type_arguments",
        "function_declaration",
        "method_declaration",
        "parameter",
        "formal_parameter",
        "local_variable_declaration",
    }:
        record("type", _type(node))

    return owner
