"""Decides which types have the methods of std.formats.json, and analyzes the calls of them."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from typing import Any

from src.analyzer.base import INSTANCE_MARK
from src.analyzer.expressions.text import base_type
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
    qualified_codegen_name,
)
from src.analyzer.type_parts import holds_refinement
from src.analyzer.types import (
    JSON,
    NONE,
    ClassType,
    EnumType,
    FunctionType,
    GenericType,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnionType,
    UnknownType,
    is_json,
)
from src.parser.decorators.statements import DERIVE
from src.parser.schema import ASTNode, ASTType

from src.analyzer.json_methods.records import OPEN_FIELDS, RecordWriter
from src.analyzer.json_methods.rows import RowWriter, has_column
from src.analyzer.json_methods.settings import SettingsWriter, has_text
from src.analyzer.json_methods.functions import (
    DERIVED_JSON,
    JSON_ERRORS,
    JSON_METHODS,
    JSON_PROTOCOLS,
    JSON_VALUES,
    MODULE,
    JSON_STATIC,
    RECORD_ONLY,
    has_names,
    json_signature,
    part_of,
)

_Problem = tuple[str | None, str | None]
_LITERALS = {
    ASTType.BOOLEAN_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.INTEGER_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.MAP_LITERAL,
    ASTType.NONE_LITERAL,
    ASTType.STRING_LITERAL,
}


_UNTYPED = UnknownType("field")


def _annotated_type(kind: SemanticType) -> SemanticType:
    """The type of a field, which is unknown here when only its default gives one."""
    return _UNTYPED if kind == NONE else kind


_RECORD_TYPES = (ClassType, RecordType, TypeParameterType, UnknownType)
_SOURCES = {"from_row": "A row becomes", "from_settings": "Settings are"}
_WRITERS = {"from_row": RowWriter, "from_settings": SettingsWriter}
# The metadata of a function that was written for a record.
_RECORD = "json_record"


def _leaves(node: ASTNode) -> Iterator[ASTNode]:
    """The values inside a literal, and inside those of its values that are literals too."""
    if node.type == ASTType.TERNARY_EXPRESSION:
        parts = node.children[1:]
    elif node.type in {ASTType.LIST_LITERAL, ASTType.MAP_LITERAL, ASTType.MAP_ENTRY, ASTType.SPREAD_EXPRESSION}:
        parts = node.children
    else:
        yield node
        return
    for part in parts:
        yield from _leaves(part)


def _is_literal(node: ASTNode) -> bool:
    if node.type == ASTType.TERNARY_EXPRESSION:
        return all(map(_is_literal, node.children[1:]))
    return (node.children[0] if node.type == ASTType.UNARY_EXPRESSION else node).type in _LITERALS


def _payload_problem(kind: SemanticType) -> _Problem | None:
    """Say which variant of an enum, or of the enum in an Option or a list, has fields."""
    while (part := part_of(kind)) is not None:
        kind = part[1]
    if not isinstance(kind, EnumType) or has_names(kind):
        return None
    variant = next(name for name in kind.variants() if kind.symbol.variants[name].declaration.children)
    return f"The variant '{variant}' of '{kind.symbol.name}' has fields, and only its name would be written", None


class JsonAnalyzerMixin:
    """Decide which types have the methods of std.formats.json, and write those of the records that derive them."""

    def _json_protocol(self: Any, method: str) -> SemanticType:
        return ProtocolType(qualified_codegen_name(JSON_METHODS[method][2], JSON_METHODS[method][0]))

    def _has_json_method(self: Any, method: str) -> bool:
        """Tell whether this file or one that it imports has the module with the functions of a method."""
        module = JSON_METHODS[method][2]
        return module in self.modules or self._lookup_symbol_by_codegen_name(JSON_ERRORS[module]) is not None

    def _names_json_protocol(self: Any, name: ASTNode) -> str | None:
        """Return which of the protocols with such a method a name means here."""
        symbol = self.current_scope.lookup(name.value)
        known = isinstance(symbol, ProtocolSymbol) and symbol.name in JSON_PROTOCOLS
        if known and symbol.type == self._json_protocol(JSON_PROTOCOLS[symbol.name]):
            return str(symbol.name)
        return None

    # Which types have one.

    def _json_problem(self: Any, kind: SemanticType, method: str) -> _Problem | None:
        """Say why a type does not have one of the methods, or return None when it has it."""
        if method in RECORD_ONLY and not isinstance(base_type(kind), _RECORD_TYPES):
            return f"{_SOURCES[method]} a record, and not a value of type {kind}", None
        if kind.wide is not None:
            if method == "to_json":
                return self._json_problem(kind.wide, method)
            return (
                f"Generic code for '{kind}' is that of {kind.wide}, which does not check the condition",
                f"Give a record that derives FromJson a field of the type '{kind}'",
            )
        if is_json(kind) or kind in JSON_VALUES or isinstance(kind, UnknownType):
            return None
        if isinstance(kind, EnumType):
            return _payload_problem(kind)
        if (part := part_of(kind)) is not None:
            return self._json_problem(part[1], method)
        base = base_type(kind)
        if isinstance(base, TypeParameterType | ProtocolType):
            return self._open_json_problem(kind, base, method)
        if isinstance(base, RecordType):
            return self._record_json_problem(kind, method)
        if isinstance(base, ClassType):
            return self._class_json_problem(kind, method)
        return f"JSON has no form for a value of type {kind}", None

    def _open_json_problem(self: Any, kind: SemanticType, base: SemanticType, method: str) -> _Problem | None:
        protocol = self._json_protocol(method)
        if isinstance(base, ProtocolType):
            covered = method == "to_json" and self._bound_covers(kind, protocol)
            return None if covered else (f"JSON has no form for a value of protocol '{kind}'", None)
        if self._writing_derived or self._bound_covers(self._type_parameter_bound_type(base.name), protocol):
            return None
        name = JSON_METHODS[method][0]
        return f"'{kind}' can be a type without '{method}'", f"Declare it as [{kind}: {name}]"

    def _record_json_problem(self: Any, kind: SemanticType, method: str) -> _Problem | None:
        symbol = self._type_symbol(base_type(kind))
        name = JSON_METHODS[method][0]
        if name not in symbol.declaration.metadata.get(DERIVED_JSON, ()):
            return f"The record '{symbol.name}' does not derive it", f"Add `@derive({name})` to '{symbol.name}'"
        # The record checked its fields where it derives the protocol, so only its type arguments are left.
        arguments = kind.arguments if isinstance(kind, GenericType) else ()
        if method == "from_json" and any(map(holds_refinement, arguments)):
            return (
                f"The code of '{symbol.name}' for a type parameter does not check the condition of a refinement",
                f"Declare a record with a field of the refined type in the place of '{symbol.name}'",
            )
        problems = (self._json_problem(argument, method) for argument in arguments)
        return next((problem for problem in problems if problem is not None), None)

    def _json_field_problem(self: Any, kind: SemanticType, method: str) -> _Problem | None:
        """Like `_json_problem`, for a field, whose type the function of the record knows with its refinements."""
        if method == "from_row":
            fits = isinstance(kind, UnknownType) or has_column(kind)
            return None if fits else _payload_problem(kind) or (f"SQLite has no value for the type {kind}", None)
        if method == "from_settings":
            fits = isinstance(kind, UnknownType) or has_text(kind)
            what = f"The text of a setting does not become a value of type {kind}"
            return None if fits else _payload_problem(kind) or (what, None)
        while method == "from_json" and holds_refinement(kind) and (kind.wide or part_of(kind)):
            kind = kind.wide or part_of(kind)[1]  # type: ignore[index]
        return self._json_problem(kind, method)

    def _class_json_problem(self: Any, kind: SemanticType, method: str) -> _Problem | None:
        symbol = self._type_symbol(base_type(kind))
        found = self._find_method(symbol, method) if isinstance(symbol, ClassSymbol) else None
        static = method in JSON_STATIC
        if found is None or found.is_static != static or not isinstance(found.type, FunctionType):
            name = getattr(symbol, "name", kind)
            return f"The class '{name}' has no method '{method}'", f"Declare `{JSON_METHODS[method][1]}` in '{name}'"
        parameters = found.type.parameters[found.type.parameter_names[:1] == ("self",) :]
        returns, wanted = found.type.returns, json_signature(symbol.type, method)
        if isinstance(returns, ResultType) and isinstance(wanted.returns, ResultType):
            returns = ResultType(base_type(returns.success), returns.error)
        if (parameters, returns) != (wanted.parameters, wanted.returns) or found.type.effects:
            return f"'{symbol.name}.{method}' is not `{JSON_METHODS[method][1]}`", None
        return None

    def _provides_json(self: Any, kind: SemanticType, name: str, method: FunctionSymbol) -> bool:
        """Report whether a type has the method that a protocol requires as std.formats.json declares it."""
        signature, own = method.type, json_signature(TypeParameterType("Self"), name)
        if not isinstance(signature, FunctionType):
            return False
        skipped = 0 if method.is_static else 1
        return (
            signature.parameters[skipped:] == own.parameters
            and signature.returns == own.returns
            and self._json_problem(kind, name) is None
        )

    def _json_conformance_problem(self: Any, protocol: ProtocolSymbol | None, kind: SemanticType) -> _Problem:
        """Say why a type does not conform to a protocol with one of the methods, as a note and a help."""
        methods = [name for name in JSON_METHODS if protocol is not None and name in protocol.methods]
        problems = (self._json_problem(kind, name) for name in methods)
        return next((problem for problem in problems if problem is not None), (None, None))

    # Calls.

    def _visit_to_json(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode | None:
        """Analyze `x.to_json()` on a value that is no object; None leaves the call to the other rules."""
        base = base_type(kind)
        if isinstance(base, TypeParameterType):
            member.metadata["json_receiver"] = kind
            return None
        if isinstance(base, (ClassType, ProtocolType)) or self._declares_member(kind, "to_json"):
            return None
        if not self._has_json_method("to_json"):
            return None
        if (problem := self._json_problem(kind, "to_json")) is not None:
            self._raise_error(
                f"The type '{kind}' has no 'to_json'", member, code="E0362", note=problem[0], help=problem[1]
            )
        self._check_call(member, json_signature(kind, "to_json"), bound=False)
        member.metadata["json_receiver"] = kind
        self._record_type(member, JSON)
        self._record_type(node, JSON)
        return node

    def _is_json_argument(self: Any, node: ASTNode, kind: SemanticType | None, symbol: object) -> bool:
        """Tell whether an argument is a literal for a parameter `T: ToJson`, which then takes it as a Json."""
        if not isinstance(kind, TypeParameterType) or MODULE not in self.modules:
            return False
        if not _is_literal(node) or not self._wants_json(kind.name, symbol):
            return False
        return all(map(self._can_be_json, _leaves(node)))

    def _can_be_json(self: Any, leaf: ASTNode) -> bool:
        """Tell whether a value in a literal may be a Json. A record or an object has a `to_json` instead."""
        kind = self._leaf_type(leaf)
        return kind is None or self._is_assignable(JSON, kind)

    def _leaf_type(self: Any, leaf: ASTNode) -> SemanticType | None:
        """The type of a name, a call of a function, or a chain of fields that is not analyzed yet, or None."""
        symbol = self.current_scope.lookup(str(leaf.value))
        if leaf.type == ASTType.CALL_EXPRESSION and isinstance(symbol, FunctionSymbol):
            return None if symbol.type_parameters else getattr(symbol.type, "returns", None)
        if leaf.type == ASTType.CALL_EXPRESSION and isinstance(symbol, ClassSymbol):
            return symbol.type  # type: ignore[no-any-return]
        if leaf.type == ASTType.RECORD_LITERAL and isinstance(symbol, RecordSymbol):
            return symbol.type  # type: ignore[no-any-return]
        if not isinstance(symbol, VariableSymbol):
            return None
        kind: SemanticType | None = symbol.type
        while leaf.type == ASTType.CLASS_MEMBER_ACCESS and leaf.children and kind is not None:
            leaf = leaf.children[0]
            kind = self._leaf_member_type(kind, leaf)
        return kind

    def _leaf_member_type(self: Any, kind: SemanticType, member: ASTNode) -> SemanticType | None:
        name, base = str(member.value), base_type(kind)
        symbol = self._type_symbol(base) if isinstance(base, ClassType | RecordType) else None
        if isinstance(symbol, RecordSymbol) and name in symbol.fields and member.type != ASTType.CALL_EXPRESSION:
            return dict(zip(symbol.fields, self._record_field_types(kind), strict=True))[name]  # type: ignore[no-any-return]
        if not isinstance(symbol, ClassSymbol) or symbol.type_parameters:
            return None
        if member.type != ASTType.CALL_EXPRESSION:
            return getattr(self._find_attribute(symbol, name), "type", None)
        method = self._find_method(symbol, name)
        return None if method is None or method.type_parameters else getattr(method.type, "returns", None)

    def _widen_to_json(
        self: Any,
        symbol: object,
        bindings: dict[str, SemanticType],
        given: Iterable[tuple[SemanticType, ASTNode | None]],
    ) -> None:
        """Take a literal for `T: ToJson` as a Json, and a type without `to_json` that converts to one, as a union."""
        if MODULE not in self.modules:
            return
        for parameter, argument in given:
            if argument is not None and self._is_json_argument(argument, parameter, symbol):
                bindings[parameter.name.partition(INSTANCE_MARK)[0]] = JSON  # type: ignore[attr-defined]
        for name, kind in bindings.items():
            if isinstance(kind, UnionType | OptionType) and self._wants_json(name, symbol):
                if self._json_problem(kind, "to_json") is not None and self._is_assignable(JSON, kind):
                    bindings[name] = JSON

    def _wants_json(self: Any, name: str, symbol: object) -> bool:
        """Tell whether the bound of a type parameter of a function is ToJson."""
        name = name.partition(INSTANCE_MARK)[0]
        for parameter, bound in zip(
            getattr(symbol, "type_parameters", ()), getattr(symbol, "type_parameter_bounds", ()), strict=False
        ):
            if parameter == name and bound is not None:
                required = self._required_protocols(self._bound_protocol(bound, None, symbol))
                return self._json_protocol("to_json") in required
        return False

    # The functions of a record.

    def _add_json_functions(self: Any) -> None:
        for node in map(self._decorated_declaration, list(self._ast.get("body", []))):
            names = node.metadata.get(DERIVE, ())
            found = {known: name for name in names if (known := self._names_json_protocol(name)) is not None}
            if not found:
                continue
            for name in found.values():
                self._check_derived_name(name, names, known=True)
                if node.type != ASTType.RECORD_DECLARATION:
                    noun = "class" if node.type == ASTType.CLASS_DECLARATION else "enum"
                    self._raise_error(
                        f"{'A' if noun == 'class' else 'An'} {noun} cannot derive {name.value}",
                        name,
                        code="E0410",
                        help="Declare a record"
                        if "Settings" in found
                        else f"Declare `{JSON_METHODS[JSON_PROTOCOLS[self._names_json_protocol(name)]][1]}` in the class"
                        if noun == "class"
                        else "Write a function that gives the text of each variant, and one that reads it",
                    )
            symbol = self.current_scope.lookup(node.value)
            closed = next((protocol for protocol in found if JSON_PROTOCOLS[protocol] in RECORD_ONLY), None)
            if closed is not None and symbol.type_parameters:
                self._raise_error(
                    f"A record with type parameters cannot derive {closed}",
                    found[closed],
                    code="E0410",
                    note="The columns of a table have the types that SQLite knows" if closed == "FromRow" else None,
                )
            node.metadata[DERIVED_JSON] = found
            node.metadata[DERIVE] = tuple(name for name in names if name not in found.values())
            self._push_type_parameters(symbol.type_parameters, symbol.type_parameter_bounds)
            try:
                kinds = [_annotated_type(self._field_type(field)) for field in node.children]
            except SemanticError:
                continue  # The analysis of the record reports it.
            finally:
                self._pop_type_parameters()
            untyped = (field for field, kind in zip(node.children, kinds, strict=True) if kind == _UNTYPED)
            if closed is not None and (field := next(untyped, None)) is not None:
                self._raise_error(
                    f"Field '{symbol.name}.{field.value.name}' needs a type, which decides what its {'column' if closed == 'FromRow' else 'text'} can have",
                    field,
                    code="E0410",
                )
            for protocol, name in found.items():
                method = JSON_PROTOCOLS[protocol]
                writer = _WRITERS.get(method, RecordWriter)
                helpers = self.modules[writer.module].codegen_symbols
                functions = getattr(writer(symbol, kinds, helpers), method)(name.token)
                for function in functions:
                    function.metadata[_RECORD] = symbol
                self._ast["body"].extend(functions)

    def _is_failed_json_function(self: Any, node: ASTNode) -> bool:
        """Tell whether a function belongs to a record with an error, which it would only repeat."""
        return id(node.metadata.get(_RECORD)) in self._failed_derives

    def _close_json_fields(self: Any, record: RecordSymbol) -> None:
        """Give the functions of a record the types that the defaults of its fields have."""
        for name, nodes in record.declaration.metadata.pop(OPEN_FIELDS, {}).items():
            for node in nodes:
                node.value = record.fields[name].type

    def _check_json_layout(self: Any, node: ASTNode, symbol: RecordSymbol) -> None:
        """Report the first field of a record that lacks a protocol which the record derives."""
        for protocol in node.metadata.get(DERIVED_JSON, ()):
            for field in node.children:
                if (declared := symbol.fields.get(field.value.name)) is None:
                    self._failed_derives.add(id(symbol))
                    return  # The field is an error itself.
                self._writing_derived = True
                try:
                    problem = self._json_field_problem(declared.type, JSON_PROTOCOLS[protocol])
                finally:
                    self._writing_derived = False
                if problem is not None:
                    self._report_field(symbol, field, problem, protocol, None)
