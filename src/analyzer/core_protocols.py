"""The protocols, the record and the enum of src/std/language/core.sl, which every module sees without an import."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from src.analyzer.generated_source import SourceParser, source_parser
from src.analyzer.core_methods import runs_by_itself
from src.analyzer.ownership.marks import finished_parameter
from src.analyzer.symbols import (
    EnumSymbol,
    FunctionSymbol,
    ProtocolSymbol,
    RecordSymbol,
    Symbol,
    VariableSymbol,
    qualified_codegen_name,
)
from src.analyzer.types import GenericType, ProtocolType, RecordType, SemanticType, TypeParameterType
from src.parser.schema import ASTNode, ASTType

CORE_MODULE = "std.language.core"
STRINGABLE = ProtocolType(qualified_codegen_name(CORE_MODULE, "Stringable"))
EQUATABLE = ProtocolType(qualified_codegen_name(CORE_MODULE, "Equatable"))
HASHABLE = ProtocolType(qualified_codegen_name(CORE_MODULE, "Hashable"))
ERROR = ProtocolType(qualified_codegen_name(CORE_MODULE, "Error"))
PIPELINE_ERROR = RecordType(qualified_codegen_name(CORE_MODULE, "PipelineError"))


def core_declarations() -> tuple[ASTNode, ...]:
    return _core_declarations(source_parser())


@lru_cache(maxsize=4)
def _core_declarations(parser: SourceParser) -> tuple[ASTNode, ...]:
    path = Path(__file__).resolve().parents[1] / "std" / "language" / "core.sl"
    lines = path.read_text(encoding="utf-8").splitlines()
    body = parser(str(path), lines)["body"]
    return tuple(node.children[0] for node in body if node.type == ASTType.EXPORT_DECLARATION)


def named_by_module(body: list[ASTNode]) -> set[str]:
    """Return the names that a module declares or imports; they hide the core protocols."""
    names = set()
    for node in body:
        while node.type in {ASTType.DECORATOR, ASTType.EXPORT_DECLARATION} and node.children:
            node = node.children[0]
        nodes = (node, *node.children) if node.type == ASTType.IMPORT_STATEMENT else (node,)
        for named in nodes:
            value = named.value
            # `from m import A as B` has the pair (A, B).
            name = value[1] if isinstance(value, tuple) else getattr(value, "name", value)
            names.add(str(named.metadata.get("alias") or name))
    return names


def _applied(parent: ProtocolSymbol) -> SemanticType:
    """A parent as its child extends it. The generic core protocols have one parameter, always named `T`."""
    arguments = tuple(TypeParameterType(name) for name in parent.type_parameters)
    return GenericType(parent.type, arguments) if arguments else parent.type


class CoreProtocolMixin:
    """Declare the core protocols in the scope of the analyzed module."""

    def _reject_finishing_operation(self: Any, method: FunctionSymbol, core: bool, node: ASTNode) -> None:
        """Reject `@finishes` on a method that an operator or a builtin calls, whose code does not show the end."""
        if finished_parameter(method) is None or (code := runs_by_itself(method, core)) is None:
            return
        self._raise_error(
            f"'{method.name}' cannot have @finishes, because `{code}` calls it",
            node,
            code="E0411",
            help="Remove @finishes, or give the method another name",
        )

    def _core_symbol(self: Any, name: str) -> Any:
        """Return what core.sl declares with this name, also in a module that hides it."""
        return self.current_scope.lookup(qualified_codegen_name(CORE_MODULE, name))

    def _names_core_protocol(self: Any, name: str) -> bool:
        """Tell whether a name means the core protocol here, so that an error can suggest it."""
        found = self.current_scope.lookup(name)
        return isinstance(found, ProtocolSymbol) and found.type.name == qualified_codegen_name(CORE_MODULE, name)

    def _bound_advice(self: Any, kind: SemanticType, name: str) -> str | None:
        return f"Declare it as [{kind}: {name}]" if self._names_core_protocol(name) else None

    def _pipeline_error(self: Any) -> RecordType:
        """Return the error of an iterator, for a module that may not name it but needs its layout."""
        self.current_scope.lookup(PIPELINE_ERROR.name)
        return PIPELINE_ERROR

    def _declare_core_record(self: Any, node: ASTNode, hidden: set[str]) -> None:
        qualified = qualified_codegen_name(CORE_MODULE, node.value)
        fields = {
            member.value.name: VariableSymbol(member.value.name, self._field_type(member)) for member in node.children
        }
        symbol = RecordSymbol(node.value, RecordType(qualified), fields=fields, declaration=node)
        symbol.codegen_name = qualified
        self._declare_when_named(symbol, hidden)

    def _declare_core_enum(self: Any, node: ASTNode, hidden: set[str]) -> None:
        qualified = qualified_codegen_name(CORE_MODULE, node.value)
        symbol = EnumSymbol(node.value, SemanticType(node.value), declaration=node, codegen_name=qualified)
        symbol.type = symbol.applied(())
        for declaration in node.children:
            name = str(declaration.value)
            kind = RecordType(qualified_codegen_name(CORE_MODULE, name.replace(".", "::")))
            variant = RecordSymbol(name, kind, declaration=declaration, codegen_name=kind.name, enum=symbol)
            symbol.variants[name.rsplit(".", 1)[1]] = variant
        self._declare_when_named(symbol, hidden)

    def _declare_when_named(self: Any, symbol: Symbol, hidden: set[str]) -> None:
        """Declare a symbol when something names it, so that other programs do not carry it."""
        qualified = str(symbol.codegen_name)
        fallback = self.current_scope.fallback
        fallback[qualified if symbol.name in hidden else symbol.name] = fallback[qualified] = symbol

    def _declare_core_protocols(self: Any) -> None:
        self.current_scope.fallback = {}
        declared: dict[str, ProtocolSymbol] = {}
        hidden = named_by_module(self._ast.get("body", []))
        for node in core_declarations():
            if node.type == ASTType.RECORD_DECLARATION:
                self._declare_core_record(node, hidden)
                continue
            if node.type == ASTType.ENUM_DECLARATION:
                self._declare_core_enum(node, hidden)
                continue
            name = node.value.name
            qualified = qualified_codegen_name(CORE_MODULE, name)
            parameters = node.value.type_parameters
            kind = ProtocolType(qualified, type_parameters=parameters)
            symbol = ProtocolSymbol(name, kind, type_parameters=parameters, declaration=node, parents=())
            symbol.codegen_name = qualified
            self._declare_protocol(node, symbol)
            # A parent is the core protocol, also in a module that hides its name.
            parents = [declared[parent.value] for parent in node.value.parents]
            symbol.parents = tuple(_applied(parent) for parent in parents)
            for parent in reversed(parents):
                symbol.methods = {**parent.methods, **symbol.methods}
            declared[name] = symbol
            if symbol.type == STRINGABLE:
                # Each class with a `to_string` has a witness for it, which `print` of a list calls.
                self.current_scope.define(qualified if name in hidden else name, symbol)
                continue
            self._declare_when_named(symbol, hidden)
