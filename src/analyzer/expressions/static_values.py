"""The values that a type creates: `int32.default()`, `Port.parse(text)`, and `T.lowest()`.

A node of such a call has the type in its metadata, as a type parameter with a bound does. A class declares or derives
an ordinary static method, which the rules of a class read.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.contracts.folding import constant
from src.analyzer.expressions.text import base_type
from src.analyzer.json_methods import JSON_STATIC, json_signature
from src.analyzer.static_values import (
    STATIC_METHODS,
    ZEROS,
    default_parts,
    has_declared_default,
    has_static_value,
    is_empty_by_default,
    static_signature,
)
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    MatrixType,
    RecordType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
)
from src.lexer import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType

_KEYWORDS = {
    kind.value.lower(): kind
    for kind in TokenAnnotationTypes
    if kind not in {TokenAnnotationTypes.NONE, TokenAnnotationTypes.ELLIPSIS, TokenAnnotationTypes.OBJECT}
}
# The types of the compiler that are no keyword, when the program has no other meaning for the name.
COMPILER_TYPES = {"Option", "Result", "Union", "Matrix", "Iterator"}
# Why a type lacks a method, and how to change that.
_Problem = tuple[str | None, str | None]


class StaticValueAnalyzerMixin:
    """Decide which types have a default, a parser, and bounds, and analyze the calls on a type."""

    def _named_type(self: Any, node: ASTNode) -> SemanticType | None:
        """Return the type of the language that stands before a member, or None for another name."""
        name = str(node.value)
        if name not in _KEYWORDS and name not in COMPILER_TYPES or not node.children:
            return None
        arguments = list(node.metadata.get("type_arguments", ()))
        written = ASTNode(
            ASTType.GENERIC_TYPE if arguments else ASTType.IDENTIFIER, _KEYWORDS.get(name, name), arguments, node.token
        )
        return self._named_value_type(self._type_from_ast(written), node)

    def _named_value_type(self: Any, kind: SemanticType, node: ASTNode) -> SemanticType:
        unknown = next((part for part in component_types(kind) if isinstance(part, UnknownType)), None)
        if unknown is not None:
            name = unknown.reason.rpartition(": ")[2] or node.value
            self._raise_error(f"Unknown type '{name}'", node, code="E0361")
        return kind

    def _named_record(self: Any, node: ASTNode, symbol: RecordSymbol) -> SemanticType:
        """Return the record that `Pair[int32].default()` names; a generic record needs its type arguments there."""
        written = node.metadata.get("type_arguments", ())
        if len(written) != len(symbol.type_parameters):
            self._raise_error(
                f"Record '{node.value}' expects {len(symbol.type_parameters)} type argument(s), got {len(written)}",
                node,
                code="E0372",
            )
        if not written:
            return symbol.type
        arguments = tuple(self._named_value_type(self._type_from_ast(item), item) for item in written)
        self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, arguments, strict=True)), node)
        return GenericType(symbol.type, arguments)

    def _visit_static_value(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode:
        """Analyze a call on a type that is no class: `member` is the call, which can stand after a module."""
        name = str(member.value)
        known = name in STATIC_METHODS or name in JSON_STATIC and self._has_json_method(name)
        if not known or member.type != ASTType.CALL_EXPRESSION:
            self._raise_error(
                f"The type '{kind}' has no static method '{name}'"
                if name not in STATIC_METHODS
                else f"The method '{name}' of a type has to be called",
                member,
                code="E0362",
                help=f"Write `{kind}.{name}(...)`, in a lambda where a function is needed"
                if name in STATIC_METHODS
                else None,
            )
        if (problem := self._static_problem(kind, name)) is not None:
            self._raise_error(
                f"The type '{kind}' has no '{name}'", member, code="E0362", note=problem[0], help=problem[1]
            )
        signature = json_signature(kind, name) if name in JSON_STATIC else static_signature(kind, name)
        self._check_call(member, signature, bound=False)
        self._set_static_value(node, member, kind, signature)
        self._record_type(member, signature.returns)
        self._record_type(node, signature.returns)
        return node

    @staticmethod
    def _set_static_value(node: ASTNode, member: ASTNode, kind: SemanticType, signature: FunctionType) -> None:
        node.type, node.children = ASTType.CLASS_MEMBER_ACCESS, [member]
        node.metadata = {"static_type": kind}
        member.metadata["receiver_type"] = kind
        member.metadata["specialized_signature"] = signature
        if kind.wide is not None and member.value == "parse":
            node.metadata["static_conditions"] = tuple(
                (check, entry.metadata["source_text"])
                for check, entry in zip(kind.symbol.checks, kind.symbol.clauses, strict=True)  # type: ignore[attr-defined]
            )

    def _default_node(self: Any, kind: SemanticType, token: Any) -> ASTNode:
        """Return the call of `default` on the type of a field, for a derived `default`."""
        member = ASTNode(ASTType.CALL_EXPRESSION, "default", [], token)
        node = ASTNode(ASTType.CLASS_MEMBER_ACCESS, str(kind), [member], token)
        signature = static_signature(kind, "default")
        self._check_call(member, signature, bound=False)
        self._set_static_value(node, member, kind, signature)
        self._record_type(member, kind)
        self._record_type(node, kind)
        return node

    # Which types have one.

    def _static_problem(self: Any, kind: SemanticType, name: str) -> _Problem | None:
        """Say why a type does not have a static method, or return None when it has it."""
        if name == "default":
            return self._default_problem(kind)
        if name in JSON_STATIC:
            return self._json_problem(kind, name)
        if kind.wide is not None and name != "parse":
            return f"The ends of {kind.wide} can break the condition of '{kind}'", f"Use `{kind.wide}.{name}()`"
        return None if has_static_value(kind.wide or kind, name) else (None, None)

    def _default_problem(self: Any, kind: SemanticType) -> _Problem | None:
        if kind.wide is not None:
            return self._refined_default_problem(kind)
        if is_empty_by_default(kind) or isinstance(kind, UnknownType):
            return None
        parts = default_parts(kind)
        if parts is not None:
            problems = ((part, self._default_problem(part)) for part in dict.fromkeys(parts))
            return next(((note or f"{part} has no default", advice) for part, (note, advice) in _found(problems)), None)
        base = base_type(kind)
        if isinstance(base, TypeParameterType):
            return self._parameter_default_problem(base)
        if isinstance(base, RecordType):
            return self._record_default_problem(kind)
        if isinstance(base, ClassType):
            return self._class_default_problem(kind)
        if isinstance(kind, MatrixType):
            return "A matrix needs its number of rows and columns", "Use `matrix.zeros([rows, columns])`"
        if isinstance(kind, TupleType):
            return f"A {kind} has one element or more", None
        return f"{kind} has no value that is a natural default", None

    def _refined_default_problem(self: Any, kind: SemanticType) -> _Problem | None:
        """Decide with the constant folder whether the default of the base meets the conditions."""
        assert kind.wide is not None
        zero = ZEROS.get(kind.wide)
        clauses = kind.symbol.clauses  # type: ignore[attr-defined]
        values = {"value": zero, **self._known_lengths()} if zero is not None else {}
        for clause in clauses:
            holds = constant(clause.metadata["condition"], values)
            if holds is not True:
                shown = f"The default of {kind.wide}"
                return (
                    f"{shown} breaks its condition: {clause.metadata['source_text']}"
                    if holds is False
                    else f"{shown} is not known to meet its condition: {clause.metadata['source_text']}",
                    None,
                )
        return None

    def _parameter_default_problem(self: Any, kind: TypeParameterType) -> _Problem | None:
        bound = self._type_parameter_bound_type(kind.name)
        protocol = self._type_symbol(base_type(bound)) if bound is not None else None
        method = protocol.methods.get("default") if isinstance(protocol, ProtocolSymbol) else None
        if self._writing_derived or method is not None and method.is_static and _gives_itself(method, kind):
            return None
        return f"'{kind}' can be a type without a default", self._bound_advice(kind, "Default")

    def _record_default_problem(self: Any, kind: SemanticType) -> _Problem | None:
        symbol = self._layout_derives(kind, "Default")
        name = self._type_symbol(base_type(kind)).name
        if symbol is None:
            return f"The record '{name}' does not derive it", f"Add `@derive(Default)` to '{name}'"
        if (kind, "default") in self._derived_checks:
            return _endless_default(name)
        self._derived_checks.add((kind, "default"))
        try:
            # The symbol has no field whose declaration is an error.
            declared = {field.value.name: field for field in symbol.declaration.children}
            for field, part in zip(symbol.fields, self._record_field_types(kind), strict=True):
                if not has_declared_default(declared[field]) and (problem := self._default_problem(part)) is not None:
                    return f"Field '{name}.{field}': {problem[0]}", problem[1]
        finally:
            self._derived_checks.discard((kind, "default"))
        return None

    def _class_default_problem(self: Any, kind: SemanticType) -> _Problem | None:
        symbol = self._type_symbol(base_type(kind))
        method = self._find_method(symbol, "default") if isinstance(symbol, ClassSymbol) else None
        if method is None or not method.is_static:
            name = getattr(symbol, "name", kind)
            return (
                f"The class '{name}' has no static method 'default'",
                "Add `@derive(Default)` to the class, or declare `static fn default() -> Self`",
            )
        owner = symbol.owner(self._method_owner(symbol, "default"))
        if owner is not symbol or method.type.parameters or method.type.effects or not _gives_class(method, symbol):
            return f"'{owner.name}.default' is {method.type}, which gives no plain '{symbol.name}'", None
        if method.declaration is None or "derived" not in method.declaration.metadata:
            return None
        return self._derived_default_problem(kind, symbol)

    def _derived_default_problem(self: Any, kind: SemanticType, symbol: ClassSymbol) -> _Problem | None:
        """Check the fields that a derived `default` fills by their types. One can lead back to the class."""
        if (kind, "default") in self._derived_checks:
            return _endless_default(symbol.name)
        self._derived_checks.add((kind, "default"))
        try:
            for name, holder, part in self._undeclared_fields(kind, symbol):
                if (problem := self._default_problem(part)) is not None:
                    return f"Field '{holder.name}.{name}': {problem[0]}", problem[1]
        finally:
            self._derived_checks.discard((kind, "default"))
        return None

    def _provides_static(self: Any, kind: SemanticType, name: str, method: FunctionSymbol) -> bool:
        """Report whether a type has the static method that a protocol requires."""
        signature, own = method.type, static_signature(TypeParameterType("Self"), name)
        return (
            isinstance(signature, FunctionType)
            and (signature.parameters, signature.returns) == (own.parameters, own.returns)
            and self._static_problem(kind, name) is None
        )

    def _reject_refined_static(self: Any, kind: SemanticType, protocol: ProtocolSymbol, node: ASTNode) -> None:
        """Reject a refinement whose generic code, which is that of its base type, would make values without a check."""
        for name in protocol.methods.keys() & {*STATIC_METHODS, *JSON_STATIC}:
            problem = (
                self._static_problem(kind, name)
                if name == "default" or name in JSON_STATIC
                else (
                    f"Generic code for '{kind}' is that of {kind.wide}, which does not check the condition",
                    f"Call `{kind}.parse(text)` where the type is known" if name == "parse" else f"Use {kind.wide}",
                )
            )
            if problem is not None:
                self._raise_error(
                    f"Type '{kind}' does not conform to protocol '{protocol.name}'",
                    node,
                    code="E0304",
                    note=problem[0],
                    help=problem[1],
                )


def _endless_default(name: str) -> _Problem:
    return f"The default of '{name}' needs another '{name}', without an end", (
        "Give one of the fields a default, or make it an `Option`"
    )


def _found(problems: Any) -> Any:
    return ((part, problem) for part, problem in problems if problem is not None)


def _gives_itself(method: FunctionSymbol, kind: SemanticType) -> bool:
    signature = method.type
    return (
        isinstance(signature, FunctionType)
        and not signature.parameters
        and (signature.returns in {kind, TypeParameterType("Self")})
    )


def _gives_class(method: FunctionSymbol, symbol: ClassSymbol) -> bool:
    returns = getattr(method.type, "returns", None)
    return isinstance(returns, SemanticType) and base_type(returns) == symbol.type
