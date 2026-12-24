"""Copies that share nothing that can change: what `clone(x)` and `x.clone()` accept.

A value that cannot change is its own copy: a number, a string, a tuple, a record, an enum. A collection copies its
elements, and an object is copied by the method `clone` of its class.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from src.analyzer.core_methods import SIGNATURES, clones_as, core_signature
from src.analyzer.expressions.equality import signature_problem
from src.analyzer.expressions.text import base_type, text_parts
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, is_persistent_class, persistent_arguments
from src.analyzer.types import (
    NONE,
    ClassType,
    EnumType,
    FunctionType,
    IteratorType,
    JunctionType,
    MatrixType,
    ProtocolType,
    RangeType,
    RecordType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
    is_printable,
)
from src.parser.schema import ASTNode, ASTType

# Why a value has no copy, and how to change that.
_Problem = tuple[str, str | None]


class CloneAnalyzerMixin:
    """Decide which values have a copy, and which method makes it."""

    def _clone_problem(
        self: Any, kind: SemanticType, seen: set[tuple[SemanticType, bool]] | None = None, *, frozen: bool = False
    ) -> _Problem | None:
        """Say why a value has no copy, or return None when it has one.

        A tuple, a record and an enum hold `frozen` copies of objects, which need no method.
        """
        seen = set() if seen is None else seen
        kind = kind.wide or kind
        plain = kind == NONE or is_printable(kind) or isinstance(kind, (MatrixType, RangeType, UnknownType))
        if plain or (kind, frozen) in seen:
            return None
        seen.add((kind, frozen))
        base = base_type(kind)
        if isinstance(kind, FunctionType):
            return "A function has no copy: it can hold variables that change", None
        if isinstance(kind, IteratorType):
            return "An iterator has no copy: reading it changes it", "Use `to_list(...)` to keep its values"
        if isinstance(kind, JunctionType):
            return "A junction has no copy", "Clone each of its values"
        parts: Iterable[SemanticType] | None = persistent_arguments(kind)
        if parts is None and isinstance(base, (ClassType, ProtocolType, TypeParameterType)):
            return None if frozen else self._method_clone_problem(kind)
        if isinstance(kind, EnumType):
            parts = [field for name in kind.symbol.variants for field in kind.fields(name).values()]
        elif isinstance(base, RecordType):
            parts = self._record_field_types(kind)
        parts = text_parts(kind) if parts is None else parts
        if parts is None:
            return f"A value of type {kind} has no copy: it stands for something outside of the program", None
        frozen = frozen or isinstance(base, (EnumType, RecordType, TupleType))
        problems = (self._clone_problem(part, seen, frozen=frozen) for part in parts)
        return next((problem for problem in problems if problem is not None), None)

    def _method_clone_problem(self: Any, kind: SemanticType) -> _Problem | None:
        if isinstance(kind, TypeParameterType):
            return self._parameter_clone_problem(kind)
        if isinstance(base := base_type(kind), ClassType):
            return self._class_clone_problem(kind)
        protocol = self._type_symbol(base)
        if isinstance(protocol, ProtocolSymbol) and core_signature(protocol.methods.get("clone")):
            return None
        return f"'{kind}' does not require 'clone'", "Extend `Cloneable` in the protocol" if self._names_core_protocol(
            "Cloneable"
        ) else None

    def _parameter_clone_problem(self: Any, kind: TypeParameterType) -> _Problem | None:
        bound = self._type_parameter_bound_type(kind.name)
        protocol = self._type_symbol(base_type(bound)) if bound is not None else None
        if (
            self._writing_derived
            or isinstance(protocol, ProtocolSymbol)
            and core_signature(protocol.methods.get("clone"))
        ):
            return None
        return f"'{kind}' can be a type without a copy", self._bound_advice(kind, "Cloneable")

    def _class_clone_problem(self: Any, kind: SemanticType) -> _Problem | None:
        symbol = self._type_symbol(base_type(kind))
        if not isinstance(symbol, ClassSymbol):
            return None  # The error of a pipeline, which cannot change.
        declare = f"Write `@derive(Cloneable)` before '{symbol.name}', or declare `{SIGNATURES['clone']}`"
        if self._find_method(symbol, "clone") is None:
            return f"'{symbol.name}' has no method 'clone'", declare
        if (problem := signature_problem(symbol, "clone")) is not None:
            return problem, f"Declare `{SIGNATURES['clone']}`"
        if (given := clones_as(symbol)) is not symbol:
            name = given.name if given is not None else "another type"
            return f"'{symbol.name}.clone' gives '{name}'", f"Declare it as `fn clone(self) -> {symbol.name}`"
        return self._derived_problem(kind, "clone")

    def _provides_clone(self: Any, kind: SemanticType, signature: FunctionType) -> bool:
        """Report whether the copy of a built-in type is the `clone` that a protocol requires."""
        return signature.returns == TypeParameterType("Self") and self._clone_problem(kind) is None

    def _visit_clone_call(self: Any, node: ASTNode) -> ASTNode:
        """Analyze `clone(value)`."""
        if len(node.children) != 1 or node.children[0].type == ASTType.NAMED_ARGUMENT:
            self._raise_error("clone expects exactly one value", node, code="E0306")
        if node.children[0].type == ASTType.SPREAD_EXPRESSION:
            self._raise_error("clone cannot spread its argument", node, code="E0381")
        if self._is_junction_expression(node.children[0]):
            self._raise_error(
                "A junction has no copy", node, TypeMismatchError, code="E0305", help="Clone each of its values"
            )
        return self._visit_method_of_call(node, node.children[0], "clone", {"core_operation": True})

    def _visit_clone_method(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode | None:
        """Analyze `x.clone()` on a type that has it from the compiler, and `clone(x)`."""
        if isinstance(kind, UnknownType):
            return None
        if "core_operation" not in member.metadata and (
            isinstance(kind, TypeParameterType)
            or persistent_arguments(kind) is None
            and self._declared_method(base_type(kind), "clone") is not None
            or self._declares_member(kind, "clone")
        ):
            return None
        if member.children:
            self._raise_error("clone expects no arguments", member, code="E0306")
        if (problem := self._clone_problem(kind)) is not None:
            note, help_text = problem
            self._raise_error(
                f"Cannot clone a value of type {kind}",
                member,
                TypeMismatchError,
                code="E0305",
                note=note,
                help=help_text,
            )
        member.metadata["provided_method"] = kind
        self._record_type(member, kind)
        self._record_type(node, kind)
        return node

    def _check_clone_method(self: Any, symbol: ClassSymbol, node: ASTNode) -> None:
        """Reject a class that would copy its objects as objects of its base class."""
        given = clones_as(symbol)
        if given is None or "clone" in symbol.methods or symbol.is_abstract or is_persistent_class(given.unique_name):
            return
        self._raise_error(
            f"Class '{symbol.name}' inherits 'clone', which gives an object of '{given.name}'",
            node,
            code="E0377",
            note=f"The copy of a '{symbol.name}' would lose its class and its fields",
            help=f"Write `@derive(Cloneable)` before '{symbol.name}', "
            f"or declare `override fn clone(self) -> {symbol.name}`",
        )


__all__ = ["CloneAnalyzerMixin"]
