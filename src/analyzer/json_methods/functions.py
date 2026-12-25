"""`from_json` and `to_json` of std.formats.json, `from_row` of std.data.sqlite, and `from_settings` of std.system.settings:
which types have them, and the functions that `@derive` writes for a record.

A class declares both methods itself. For any other type, a call of one is a call of a function: that of std.formats.json for
a type of the language, such as `list_from_json[T]`, or that of the record, which is written as source here. So
generics, imports, purity and ownership need no rule of their own beside `json_function`, which finds the function of a
type.
"""

from __future__ import annotations


from src.analyzer.standard import DATABASE_ROW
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
    NONE,
    STRING,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    is_json,
)

MODULE = "std.formats.json"
SQLITE = "std.data.sqlite"
SETTINGS = "std.system.settings"
# The method of each protocol, how to declare it, and the module that has the protocol.
JSON_PROTOCOLS = {"FromJson": "from_json", "ToJson": "to_json", "FromRow": "from_row", "Settings": "from_settings"}
JSON_METHODS = {
    "from_json": ("FromJson", "static fn from_json(value: Json) -> Result[Self, JsonError]", MODULE),
    "to_json": ("ToJson", "fn to_json(self) -> Json", MODULE),
    "from_row": ("FromRow", "static fn from_row(row: Row) -> Result[Self, SqliteError]", SQLITE),
    "from_settings": ("Settings", "static fn from_settings(given: Given) -> Result[Self, SettingsError]", SETTINGS),
}
# Those that a type has, and no value of it.
JSON_STATIC = {"from_json", "from_row", "from_settings"}
# Those that only a record without type parameters has, when it derives them.
RECORD_ONLY = {"from_row", "from_settings"}
# The metadata of a record with the names of these protocols in its `@derive`.
DERIVED_JSON = "derived_json"
JSON_SCALARS = {BOOL, BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}
# What has one form in JSON. A None is a null there, but a column of a database and a setting have no place for it.
JSON_VALUES = {*JSON_SCALARS, NONE}
JSON_ERROR = qualified_codegen_name(MODULE, "JsonError")
SQLITE_ERROR = qualified_codegen_name(SQLITE, "SqliteError")
SETTINGS_ERROR = qualified_codegen_name(SETTINGS, "SettingsError")
SETTINGS_GIVEN = ClassType(qualified_codegen_name(SETTINGS, "Given"))
SECRET = ClassType(qualified_codegen_name(SETTINGS, "Secret"))
# The error of each module, which a program that has the module knows.
JSON_ERRORS = {MODULE: JSON_ERROR, SQLITE: SQLITE_ERROR, SETTINGS: SETTINGS_ERROR}


def part_of(kind: SemanticType) -> tuple[str, SemanticType] | None:
    """Return what holds the values of a type, as std.formats.json names it, and the type of those values."""
    if isinstance(kind, OptionType):
        return "option", kind.inner
    if isinstance(kind, CollectionType) and kind.name.startswith("list["):
        return "list", kind.element
    return ("map", kind.value) if isinstance(kind, MapType) and kind.key == STRING else None


def has_names(kind: SemanticType) -> bool:
    """Tell whether a type is an enum whose values are only names: no variant has fields."""
    if not isinstance(kind, EnumType):
        return False
    return not any(kind.symbol.variants[name].declaration.children for name in kind.variants())


def json_function(kind: SemanticType, method: str) -> tuple[str, tuple[SemanticType, ...]] | None:
    """Return the name in the generated code and the type arguments of the function for a type, or None for a class."""
    if method in RECORD_ONLY:
        return (f"{kind.name}${method}", ()) if isinstance(kind, RecordType) else None
    kind = kind.wide or kind
    if is_json(kind) or kind in JSON_VALUES:
        return qualified_codegen_name(MODULE, f"{'json' if is_json(kind) else kind}_{method}"), ()
    if isinstance(kind, EnumType):
        return qualified_codegen_name(MODULE, f"enum_{method}"), (kind,)
    if (part := part_of(kind)) is not None:
        return qualified_codegen_name(MODULE, f"{part[0]}_{method}"), (part[1],)
    base = kind.base if isinstance(kind, GenericType) else kind
    if not isinstance(base, RecordType):
        return None
    return f"{base.name}${method}", kind.arguments if isinstance(kind, GenericType) else ()


def json_signature(kind: SemanticType, method: str) -> FunctionType:
    if method == "to_json":
        return FunctionType(method, (), JSON, parameter_names=())
    if method == "from_row":
        returns = ResultType(kind, RecordType(SQLITE_ERROR))
        return FunctionType(method, (DATABASE_ROW,), returns, parameter_names=("row",))
    if method == "from_settings":
        returns = ResultType(kind, RecordType(SETTINGS_ERROR))
        return FunctionType(method, (SETTINGS_GIVEN,), returns, parameter_names=("given",))
    return FunctionType(method, (JSON,), ResultType(kind, RecordType(JSON_ERROR)), parameter_names=("value",))
