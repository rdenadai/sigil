"""`from_json` and `to_json` of std.json: which types have them, and the functions that `@derive` writes for a record.

A class declares both methods itself. For any other type, a call of one is a call of a function: that of std.json for a
type of the language, such as `list_from_json[T]`, or that of the record, which is written as source here. So generics,
imports, purity and ownership need no rule of their own beside `json_function`, which finds the function of a type.
"""

from __future__ import annotations


from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    BOOL,
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    JSON,
    STRING,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    is_json,
)

MODULE = "std.json"
# The method of each protocol, and how to declare it.
JSON_PROTOCOLS = {"FromJson": "from_json", "ToJson": "to_json"}
JSON_METHODS = {
    "from_json": ("FromJson", "static fn from_json(value: Json) -> Result[Self, JsonError]"),
    "to_json": ("ToJson", "fn to_json(self) -> Json"),
}
# The metadata of a record with the names of the two protocols in its `@derive`.
DERIVED_JSON = "derived_json"
JSON_SCALARS = {BOOL, BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}
JSON_ERROR = qualified_codegen_name(MODULE, "JsonError")


def part_of(kind: SemanticType) -> tuple[str, SemanticType] | None:
    """Return what holds the values of a type, as the functions of std.json name it, and the type of those values."""
    if isinstance(kind, OptionType):
        return "option", kind.inner
    if isinstance(kind, CollectionType) and kind.name.startswith("list["):
        return "list", kind.element
    return ("map", kind.value) if isinstance(kind, MapType) and kind.key == STRING else None


def json_function(kind: SemanticType, method: str) -> tuple[str, tuple[SemanticType, ...]] | None:
    """Return the name in the generated code and the type arguments of the function for a type, or None for a class."""
    kind = kind.wide or kind
    if is_json(kind) or kind in JSON_SCALARS:
        return qualified_codegen_name(MODULE, f"{'json' if is_json(kind) else kind}_{method}"), ()
    if (part := part_of(kind)) is not None:
        return qualified_codegen_name(MODULE, f"{part[0]}_{method}"), (part[1],)
    base = kind.base if isinstance(kind, GenericType) else kind
    if not isinstance(base, RecordType):
        return None
    return f"{base.name}${method}", kind.arguments if isinstance(kind, GenericType) else ()


def json_signature(kind: SemanticType, method: str) -> FunctionType:
    if method == "to_json":
        return FunctionType(method, (), JSON, parameter_names=())
    return FunctionType(method, (JSON,), ResultType(kind, RecordType(JSON_ERROR)), parameter_names=("value",))
