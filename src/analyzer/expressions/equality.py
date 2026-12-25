"""Equality and hashing: what `==`, `in`, `contains`, set elements, map keys and `hash(x)` accept.

The built-in types compare and hash their contents. A class gives its own rule with `equals` and `hash`, and compares
the identity of its objects otherwise.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.core_methods import SIGNATURES, core_method_root, equality_root, method_root
from src.analyzer.core_protocols import EQUATABLE, HASHABLE
from src.analyzer.expressions.text import base_type, text_parts
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.tasks import DEFERRED_HANDLE_COMPARISON
from src.analyzer.type_parts import subject_members
from src.analyzer.types import (
    BOOL,
    INT32,
    INT64,
    NONE,
    ClassType,
    FunctionType,
    IteratorType,
    JunctionType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType


def signature_problem(symbol: ClassSymbol, name: str) -> str | None:
    root = method_root(symbol, name)
    if root is None or core_method_root(symbol, name) is not None:
        return None
    effects = ", ".join(sorted(getattr(root.methods[name].type, "effects", ())))
    if effects:
        return f"'{symbol.name}.{name}' performs {effects}, and the runtime calls it where no handler can run"
    return f"'{symbol.name}.{name}' does not have the signature that the built-in operation calls"


def key_problem(symbol: ClassSymbol) -> tuple[str, str] | None:
    """Say why the objects of a class cannot be keys, and how to change that."""
    problem = signature_problem(symbol, "equals")
    if problem is not None:
        return problem, f"Declare it as `{SIGNATURES['equals']}`"
    if equality_root(symbol) is None:
        return None
    problem = signature_problem(symbol, "hash")
    if problem is None and method_root(symbol, "hash") is None:
        problem = f"'{symbol.name}' has 'equals' and no 'hash': a set would lose equal objects with different hashes"
    return (problem, f"Declare `{SIGNATURES['hash']}`, equal for equal objects") if problem else None


class EqualityAnalyzerMixin:
    """Check the methods of a class where a built-in operation calls them."""

    def _equality_problem(self: Any, kind: SemanticType) -> str | None:
        """Say why two values cannot be compared, when a class inside has another method named `equals`."""
        if kind in self._comparable_types:
            return None
        self._comparable_types.add(kind)  # A type that contains itself has no more parts to check.
        if isinstance(base_type(kind), ClassType):
            symbol = self._type_symbol(base_type(kind))
            problem = signature_problem(symbol, "equals") if isinstance(symbol, ClassSymbol) else None
            if problem is None and (derived := self._derived_problem(kind, "equals")) is not None:
                problem = derived[0]
        else:
            parts = kind.members if isinstance(kind, JunctionType) else text_parts(kind) or ()
            problem = next((found for part in parts if (found := self._equality_problem(part))), None)
        if problem is not None:
            self._comparable_types.discard(kind)
        return problem

    @staticmethod
    def _possible_types(left: SemanticType, right: SemanticType) -> str | None:
        """Say what an Option or a union in a comparison that has no answer can be."""
        for kind in (left, right):
            if (members := subject_members(kind)) is not None:
                names = ["None" if part == NONE else str(part) for part in members]
                return f"{kind} can only be {', '.join(names[:-1])} or {names[-1]}"
        return None

    def _require_equality(self: Any, kind: SemanticType, node: ASTNode) -> None:
        if problem := self._equality_problem(kind):
            self._raise_error(
                f"Cannot compare values of type {kind}",
                node,
                TypeMismatchError,
                code="E0300",
                note=problem,
                help=f"Declare it as `{SIGNATURES['equals']}`, or give the method another name",
            )

    def _check_class_key(self: Any, kind: SemanticType, node: ASTNode | None, use: str) -> None:
        """Keep the first use of a class as a key, whose methods may be declared later."""
        symbol = self._type_symbol(base_type(kind))
        if isinstance(symbol, ClassSymbol):
            self._class_keys.setdefault(kind, (symbol, node, f"{use} type '{kind}' is not hashable"))

    def _report_class_keys(self: Any) -> None:
        for kind, (symbol, node, message) in self._class_keys.items():
            if (problem := key_problem(symbol) or self._derived_problem(kind, "hash")) is not None:
                try:
                    self._raise_error(message, node, code="E0305", note=problem[0], help=problem[1])
                except SemanticError as error:
                    self.diagnostics.append(error)

    def _check_hash_method(self: Any, symbol: ClassSymbol) -> None:
        """Reject a class whose `hash` promises equal hashes for equal objects, and does not say which are equal.

        A type that has `equals` and no `hash` gives its objects one hash, so a subclass cannot add another.
        """
        root = equality_root(symbol)
        if core_method_root(symbol, "hash") is not symbol or root is symbol:
            return
        if root is not None:
            self._raise_error(
                f"Class '{symbol.name}' declares 'hash', and '{root.name}', which declares 'equals', has none",
                symbol.methods["hash"].declaration,
                code="E0377",
                note=f"A set of '{root.name}' would hash an object of '{symbol.name}' without this method",
                help=f"Declare `{SIGNATURES['hash']}` in '{root.name}', beside 'equals'",
            )
        self._raise_error(
            f"Class '{symbol.name}' has 'hash' and no 'equals'",
            symbol.methods["hash"].declaration,
            code="E0377",
            note=signature_problem(symbol, "equals"),
            help=f"Declare `{SIGNATURES['equals']}` too, or give 'hash' another name",
        )

    # The methods that a type has from the compiler.

    def _has_equality(self: Any, kind: SemanticType, *, hashed: bool) -> bool:
        """Report whether the operation of a built-in type, record or class is `equals`, and also `hash`."""
        if isinstance(kind, (FunctionType, IteratorType, JunctionType)) or self._held_handle(kind):
            return False
        if hashed:
            pending = [kind]
            while pending:
                part = pending.pop()
                symbol = self._type_symbol(base_type(part)) if isinstance(base_type(part), ClassType) else None
                if isinstance(symbol, ClassSymbol) and (key_problem(symbol) or self._derived_problem(part, "hash")):
                    return False
                pending.extend(text_parts(part) or ())
            try:
                self._validate_hashable_key(kind)
            except SemanticError:
                return False
        return self._equality_problem(kind) is None

    def _provides_equality(self: Any, kind: SemanticType, name: str, signature: FunctionType) -> bool:
        if name == "hash":
            return signature.returns == INT64 and self._has_equality(kind, hashed=True)
        return (
            signature.parameter_names == ("self", "other")
            and signature.parameters[1] == TypeParameterType("Self")
            and signature.returns == BOOL
            and self._has_equality(kind, hashed=False)
        )

    def _uses_identity(self: Any, protocol: ProtocolSymbol, name: str, class_symbol: ClassSymbol) -> bool:
        """Report whether the identity of an object stands for the `equals` or `hash` that a bound asks for."""
        needed = {"equals": EQUATABLE, "hash": HASHABLE}.get(name)
        return (
            needed is not None
            and needed in (protocol.type, *self._protocol_closure(protocol.type))
            and method_root(class_symbol, "equals") is None
            and method_root(class_symbol, "hash") is None
        )

    def _visit_equality_method(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode | None:
        """Analyze `x.equals(y)`, `x.compare(y)` and `x.hash()` on a type that has them from the compiler, and `hash(x)`."""
        base = base_type(kind)
        if isinstance(kind, UnknownType):
            return None
        if "core_operation" not in member.metadata and (
            isinstance(kind, TypeParameterType)
            or self._declared_method(base, member.value) is not None
            or self._declares_member(kind, member.value)
        ):
            return None
        if member.value == "compare":
            if self._order_problem(kind) is not None:
                return None
            signature = FunctionType("compare", (kind,), INT32, parameter_names=("other",))
            self._visit_member_arguments(member, {"other": kind})
        elif member.value == "hash":
            self._validate_hashable_key(kind, member, use="Hashed value")
            if self._contains_type_parameter(kind) and not self._writing_derived:
                member.metadata[DEFERRED_HANDLE_COMPARISON] = ("hash", kind, kind)
            signature = FunctionType("hash", (), INT64)
        else:
            self._check_handle_comparison("==", kind, kind, member)
            signature = FunctionType("equals", (kind,), BOOL, parameter_names=("other",))
            self._visit_member_arguments(member, {"other": kind})
        self._check_call(member, signature, bound=False)
        member.metadata["provided_method"] = kind
        self._record_type(member, signature.returns)
        self._record_type(node, signature.returns)
        return node

    def _visit_hash_call(self: Any, node: ASTNode) -> ASTNode:
        """Analyze `hash(value)`, which gives the hash that a set uses, also when a class has another `hash`."""
        if len(node.children) != 1 or node.children[0].type == ASTType.NAMED_ARGUMENT:
            self._raise_error("hash expects exactly one value", node, code="E0306")
        if node.children[0].type == ASTType.SPREAD_EXPRESSION:
            self._raise_error("hash cannot spread its argument", node, code="E0381")
        if self._is_junction_expression(node.children[0]):
            self._raise_error(
                "A junction has no hash", node, TypeMismatchError, code="E0305", help="Hash each of its values"
            )
        return self._visit_method_of_call(node, node.children[0], "hash", {"core_operation": True})

    def _declared_method(self: Any, base: SemanticType, name: str) -> FunctionSymbol | None:
        symbol = self._type_symbol(base) if hasattr(base, "name") else None
        if isinstance(symbol, ProtocolSymbol):
            return symbol.methods.get(name)
        return self._find_method(symbol, name) if isinstance(symbol, ClassSymbol) else None
