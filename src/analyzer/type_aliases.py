"""Type aliases: `type Fields = Union[MultiMap[string, string], map[string, string]]`.

An alias is only another name. The alias of a declared type, such as a record, becomes the symbol of that type, as an
import with `as` does. Any other alias keeps the type itself. Its names belong to the module that declares it, so an
importer needs none of them.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from src.analyzer.schema import SemanticError
from src.analyzer.symbols import (
    AliasSymbol,
    ClassSymbol,
    EnumSymbol,
    HandleSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    RefinementSymbol,
    SymbolTable,
)
from src.analyzer.type_system.bounds import protocol_base
from src.analyzer.type_system.resolution import ANNOTATION_TYPES
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    ClassType,
    EnumType,
    GenericType,
    MatrixType,
    SemanticType,
    UnionType,
    UnknownType,
)
from src.lexer import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType

_DECLARED = (ClassSymbol, EnumSymbol, HandleSymbol, ProtocolSymbol, RecordSymbol, RefinementSymbol)

# The types that a call converts a value to, as in `int64(x)`.
_CASTS: dict[SemanticType | None, TokenAnnotationTypes] = {
    kind: token
    for token, kind in ANNOTATION_TYPES.items()
    if kind in {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING, CHAR, BOOL}
}


def _module_scope(analyzer: Any) -> SymbolTable:
    scope: SymbolTable = analyzer.current_scope
    while scope.enclosing_scope is not None:
        scope = scope.enclosing_scope
    return scope


def _resolved(
    bounds: tuple[ASTNode | str | None, ...], renamed: dict[str, ASTNode]
) -> tuple[ASTNode | str | None, ...]:
    return tuple(renamed.get(bound, bound) if isinstance(bound, str) else bound for bound in bounds)


class TypeAliasMixin:
    """Declare the aliases of a module, and give their types."""

    def _predeclare_aliases(self: Any) -> None:
        """Reserve the names. Nothing that an alias can name is declared yet."""
        for node in self._ast.get("body", []):
            if node.type != ASTType.TYPE_ALIAS_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Type '{node.value}' already declared", node, code="E0360")
            self.current_scope.define(node.value, AliasSymbol(node.value, UnknownType("open alias"), declaration=node))

    def _bind_aliases(self: Any) -> None:
        """Give each alias of a type that is declared by now the symbol of that type."""
        symbols = self.current_scope.symbols
        waiting = [name for name, symbol in symbols.items() if isinstance(symbol, AliasSymbol) and not symbol.is_known]
        bound = True
        while bound:
            bound = False
            for name in list(waiting):
                base = symbols[name].declaration.metadata["base"]
                target = self.current_scope.lookup(str(base.value)) if base.type == ASTType.IDENTIFIER else None
                if isinstance(target, _DECLARED) and not getattr(target, "type_parameters", ()):
                    self.current_scope.define(name, target)
                    waiting.remove(name)
                    bound = True

    def _write_alias_bases(self: Any) -> None:
        """Write `Box[int32]` in place of its alias in `class IntBoxes(IntBox)`."""
        for node in map(self._decorated_declaration, self._ast.get("body", [])):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            written = list(node.metadata.get("base_type_arguments", ()))
            for index, base in enumerate(written):
                symbol = self.current_scope.lookup(str(base.value))
                kind = self._alias_type(symbol) if isinstance(symbol, AliasSymbol) else None
                if isinstance(kind, GenericType) and isinstance(self._type_symbol(kind.base), ClassSymbol):
                    self._expand_alias(base, symbol)
                    written[index] = ASTNode(
                        ASTType.GENERIC_TYPE, base.value, list(base.metadata.pop("type_arguments")), base.token
                    )
            bases = tuple(str(base.value) for base in written)
            if written and bases != node.metadata["bases"]:
                node.metadata |= {"bases": bases, "base_type_arguments": tuple(written)}
                declared = self.current_scope.lookup(node.value)
                declared.bases, declared.type = bases, ClassType(declared.codegen_name, bases)

    def _write_renamed_bounds(self: Any) -> None:
        """Resolve each bound that names a protocol by an alias or behind its module, which another module cannot look up."""
        symbols = dict(self.current_scope.symbols)
        named = [(name, symbol) for name, symbol in symbols.items() if symbol.name != name]
        for name, symbol in symbols.items():
            if isinstance(symbol, ModuleSymbol):
                named += [(f"{name}.{member}", kind) for member, kind in symbol.members.items()]
        renamed = {
            name: ASTNode(ASTType.IDENTIFIER, symbol.name, [], None, {"bound_type": symbol.type})
            for name, symbol in named
            if isinstance(symbol, ProtocolSymbol) and not symbol.type_parameters
        }
        # A lookup can add a protocol of the language to the symbols.
        for name, symbol in list(self._visible_aliases()):
            if "." not in name and self.current_scope.lookup(name) is not symbol:
                continue  # Not imported
            if (bound := self._protocol_alias(symbol)) is not None:
                renamed[name] = bound
        if not renamed:
            return
        for node in self._run_nodes(self._ast.get("body", []), lambdas=True):
            if bounds := node.metadata.get("type_parameter_bounds"):
                node.metadata["type_parameter_bounds"] = _resolved(bounds, renamed)
            declaration = getattr(node.value, "fn", node.value)
            if bounds := getattr(declaration, "type_parameter_bounds", None):
                declaration.type_parameter_bounds = _resolved(bounds, renamed)
            if node.type == ASTType.PROTOCOL_DECLARATION:
                self.current_scope.lookup(node.value.name).type_parameter_bounds = node.value.type_parameter_bounds

    def _protocol_alias(self: Any, symbol: AliasSymbol) -> ASTNode | None:
        """Return the bound that an alias of a generic protocol stands for, as `Show[int32]`."""
        seen: list[AliasSymbol] = []
        while not symbol.is_known:
            base = symbol.declaration.metadata["base"]
            seen.append(symbol)
            target = self.current_scope.lookup(str(base.value))
            if base.type == ASTType.GENERIC_TYPE:
                # Its arguments can name types that are not declared yet.
                return base if isinstance(target, ProtocolSymbol) else None
            if (
                base.type != ASTType.IDENTIFIER
                or not isinstance(target, AliasSymbol)
                or any(target is one for one in seen)
            ):
                return None
            symbol = target
        if protocol_base(symbol.type) is None:
            return None
        return ASTNode(ASTType.IDENTIFIER, symbol.name, [], None, {"bound_type": symbol.type})

    def _check_aliases(self: Any) -> None:
        """Resolve every alias, now that all types have their names."""
        self._bind_aliases()
        types_named, self._types_named = self._types_named, True
        try:
            for symbol in list(self.current_scope.symbols.values()):
                if isinstance(symbol, AliasSymbol):
                    try:
                        self._alias_type(symbol)
                    except SemanticError as error:
                        self.diagnostics.append(error)
                        symbol.type, symbol.is_known = UnknownType(f"unknown type: {symbol.name}"), True
        finally:
            self._types_named = types_named

    def _alias_type(self: Any, symbol: AliasSymbol) -> SemanticType:
        """Return the type that an alias names, read where the alias is declared."""
        if symbol.is_known:
            return symbol.type
        if any(symbol is other for other in self._open_aliases):
            self._raise_error(
                f"The type '{symbol.name}' has no end: it names itself",
                symbol.declaration,
                code="E0400",
                help="Declare a record, an enum or a class, which can hold values of its own type",
            )
        scope = _module_scope(self)
        state = {
            "current_scope": scope,
            "_type_parameters": [],
            "_class_stack": [],
            "_protocol_self_type": None,
            "_protocol_associated_types": (),
            "_signature_constants": self._top_level_compile_time_values,
            "_c_callback_parameter": False,
        }
        previous = {name: getattr(self, name) for name in state}
        noted = len(self._unknown_type_names)
        self._open_aliases.append(symbol)
        vars(self).update(state)
        try:
            kind: SemanticType = self._type_from_ast(symbol.declaration.metadata["base"])
        finally:
            vars(self).update(previous)
            self._open_aliases.pop()
            del self._unknown_type_names[noted:]  # The declaration reports them.
        if self._types_named:
            symbol.type, symbol.is_known = kind, True
        return kind

    def _visit_TypeAliasDeclaration(self: Any, node: ASTNode) -> None:
        if not any(node is declaration for declaration in self._ast["body"]):
            self._raise_error(f"The type '{node.value}' has to be declared outside of functions", node, code="E0400")

    # An alias in an expression: `Table()`, `Pair { a: 1, b: 2 }`, `Size.parse(text)`.

    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        return self._visit_named_type(node, self._expand_alias(node))  # type: ignore[no-any-return]

    def _visit_module_alias(self: Any, node: ASTNode, member: ASTNode, symbol: AliasSymbol) -> ASTNode:
        """Analyze `shapes.Table()` and `shapes.Table.default()` as the same without the module."""
        kind = self._expand_alias(member, symbol)
        node.type, node.value, node.children, node.metadata = (
            member.type,
            member.value,
            member.children,
            member.metadata,
        )
        return self._visit_named_type(node, kind)  # type: ignore[no-any-return]

    def _visit_named_type(self: Any, node: ASTNode, kind: SemanticType | None) -> ASTNode:
        if kind is not None and node.type == ASTType.CLASS_MEMBER_ACCESS and node.children:
            return self._visit_static_value(node, node.children[0], kind)  # type: ignore[no-any-return]
        if kind in _CASTS and len(node.children) == 1 and node.children[0].type != ASTType.NAMED_ARGUMENT:
            node.type, node.value = ASTType.CAST_EXPRESSION, _CASTS[kind]
            return self.visit(node)  # type: ignore[no-any-return]
        if kind is not None:
            self._raise_error(f"'{node.value}' names a type, not a function", node, code="E0364")
        if node.type == ASTType.CALL_EXPRESSION:
            return super()._visit_CallExpression(node)  # type: ignore[misc,no-any-return]
        return super()._visit_ClassMemberAccess(node)  # type: ignore[misc,no-any-return]

    def _visit_ClassMemberAccess(self: Any, node: ASTNode) -> ASTNode:
        return self._visit_named_type(node, self._expand_alias(node))  # type: ignore[no-any-return]

    def _visit_RecordLiteral(self: Any, node: ASTNode) -> ASTNode:
        if "." in node.value and isinstance(self.current_scope.lookup(node.value), AliasSymbol):
            self._raise_error(
                f"'{node.value}' is not a plain name",
                node,
                code="E0438",
                help="A record literal takes a plain name: import the type by name to build it",
            )
        self._expand_alias(node)
        return super()._visit_RecordLiteral(node)  # type: ignore[misc,no-any-return]

    def _analyze_pattern(self: Any, pattern: ASTNode, subject_type: SemanticType) -> dict[str, SemanticType]:
        if pattern.type == ASTType.STRUCT_PATTERN:
            self._expand_alias(pattern)
        return super()._analyze_pattern(pattern, subject_type)  # type: ignore[misc,no-any-return]

    def _expand_alias(self: Any, node: ASTNode, symbol: object = None) -> SemanticType | None:
        """Write the type of an alias in place of the alias that `node` names.

        The result is the type when it is one of the language, as a number or a union.
        """
        variant = ""
        if symbol is None and not {"resolved_symbol", "receiver_type"} & node.metadata.keys():
            name, dot, variant = str(node.value).partition(".")
            variant = dot + variant
            symbol = self.current_scope.lookup(name)
        if not isinstance(symbol, AliasSymbol):
            return None
        if node.metadata.get("type_arguments"):
            self._raise_error(f"Type '{node.value}' has no parameters", node, code="E0372")
        kind: SemanticType = self._alias_type(symbol)
        self._require_known(kind)
        arguments: tuple[SemanticType, ...] = ()
        if isinstance(kind, (EnumType, GenericType)) and kind.arguments:
            arguments = kind.arguments
            declared = kind.symbol if isinstance(kind, EnumType) else self._type_symbol(kind.base)
            node.value = declared.codegen_name
            # The module of the type can be one that this module does not import.
            _module_scope(self).define(node.value, declared)
            node.value += variant
        elif isinstance(kind, MatrixType):
            node.value, arguments = "Matrix", (kind.element,)
        else:
            return kind
        if arguments:
            node.metadata["type_arguments"] = tuple(
                ASTNode(ASTType.IDENTIFIER, argument, [], node.token) for argument in arguments
            )
        return None

    def _name_aliases(self: Any, texts: tuple[str, str | None, str | None]) -> tuple[str, str | None, str | None]:
        """Write the alias of a union in a message, its note and its help, in place of all the members.

        A union always comes from an annotation. A list or a map can come from a literal, so it keeps its own name.
        """
        if not any(text and "Union[" in text for text in texts):
            return texts
        message, note, help = texts
        named = []
        for name, symbol in self._visible_aliases():
            union = str(symbol.type)
            if not (symbol.is_known and isinstance(symbol.type, UnionType)):
                continue
            if any(text and union in text for text in (message, note, help)):
                message = message.replace(union, name)
                note, help = (text and text.replace(union, name) for text in (note, help))
                named.append(f"{name} is {union}")
        return message, ". ".join([*([note] if note else []), *named]) or None, help

    def _visible_aliases(self: Any) -> Iterator[tuple[str, AliasSymbol]]:
        """Yield the aliases that the module names, and those of the modules that it imports."""
        modules = []
        for name, symbol in _module_scope(self).symbols.items():
            if isinstance(symbol, AliasSymbol):
                yield name, symbol
            elif isinstance(symbol, ModuleSymbol):
                modules.append((f"{name}.", symbol))
        for node in self._ast.get("body", []):
            if node.type == ASTType.IMPORT_STATEMENT and node.children and node.value in self.modules:
                modules.append(("", self.modules[node.value]))
        for prefix, module in modules:
            for name, symbol in module.members.items():
                if isinstance(symbol, AliasSymbol):
                    yield prefix + name, symbol


__all__ = ["TypeAliasMixin"]
