"""Help for the names of std that SEP-061 replaced: the string `code` of its errors, and two of std.files.io."""

from __future__ import annotations

from src.analyzer.standard import STD_ERRORS
from src.analyzer.symbols import RecordSymbol
from src.analyzer.types import EnumType
from src.parser.schema import ASTNode, ASTType

_RENAMED = {("std.files.io", "read_file"): "read_bytes", ("std.files.io", "write_file"): "write_bytes"}


def renamed_member_help(module_name: str, name: str) -> str | None:
    """The new name of a function that a program still imports or calls by its old one."""
    new_name = _RENAMED.get((module_name, name))
    return None if new_name is None else f"Use {module_name.rpartition('.')[2]}.{new_name}, the new name of {name}"


def mark_compared_code(comparison: ASTNode) -> None:
    """Keep the text that `error.code` is compared with, which its error can then translate."""
    texts = [side.value for side in comparison.children if side.type == ASTType.STRING_LITERAL]
    if len(texts) != 1:
        return
    for side in comparison.children:
        while side.type == ASTType.CLASS_MEMBER_ACCESS and side.children:
            side = side.children[0]
        if side.type == ASTType.CLASS_MEMBER_ACCESS and side.value == "code":
            side.metadata["compared_code"] = str(texts[0])


def old_code_help(record: RecordSymbol, field: ASTNode) -> str | None:
    """How to write what the `code` of an error of std said, or None for another field or record."""
    if str(field.value) != "code" or record.type not in STD_ERRORS:
        return None
    reason = record.fields["reason"].type
    assert isinstance(reason, EnumType)
    enum, code = reason.symbol.name, field.metadata.get("compared_code", "")
    variant = "".join(part.capitalize() for part in code.split("_"))
    if variant in reason.symbol.variants:
        return f"Compare 'reason' with {enum}.{variant} instead, and import {enum}"
    if code == f"{STD_ERRORS[record.type]}_failure" and "Other" in reason.symbol.variants:
        return f"Match 'reason' instead, with `Other {{ errno }}` of {enum} for this code"
    return f"Use 'reason', a value of the enum {enum}, such as {enum}.{next(iter(reason.symbol.variants))}"
