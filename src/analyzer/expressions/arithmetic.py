"""Arithmetic through the core protocols: `+`, `-`, `*` and `/` on objects and records, and `x.add(y)` on numbers.

An operator on an object is a call that the program could write itself, so `a + b` becomes `a.add(b)`. Effects, purity,
contracts, ownership and code generation then follow the call as any other.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any

from src.analyzer.core_methods import ARITHMETIC, SIGNATURES, core_method_root, core_signature
from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.expressions.equality import method_root
from src.analyzer.expressions.text import base_type
from src.analyzer.symbols import ClassSymbol, ModuleSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import (
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    ClassType,
    FunctionType,
    GenericType,
    JunctionType,
    MatrixType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

OPERATORS = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide"}
_OPERATOR_TOKENS = {token: OPERATORS[token.value] for token in TokenOperator if token.value in OPERATORS}
_FLOATS = {FLOAT32, FLOAT64, COMPLEX}
_SIGNED = {INT8, INT32, INT64}
# Why a type does not have an operation, and how to change that.
_Problem = tuple[str | None, str | None]


class ArithmeticAnalyzerMixin:
    """Give an operator the method of its core protocol."""

    def _arithmetic_problem(self: Any, kind: SemanticType, name: str) -> _Problem | None:
        """Say why the values of a type have no `add` or another of its kind, or return None when they have it."""
        kind = kind.wide or kind
        protocol = ARITHMETIC[name][0]
        if kind in _FLOATS or kind in _SIGNED and name != "divide":
            return None
        if kind == BYTE and name not in {"divide", "negate"}:
            return None
        if isinstance(kind, MatrixType):
            if name == "negate":
                return None, "Use `m.negate()`"
            if name != "divide" or kind.element in _FLOATS:
                return None
            return "The quotient of two matrices of integers has floats", None
        if isinstance(kind, TypeParameterType):
            bound = self._type_parameter_bound_type(kind.name)
            symbol = self._type_symbol(base_type(bound)) if bound is not None else None
            if self._writing_derived or isinstance(symbol, ProtocolSymbol) and core_signature(symbol.methods.get(name)):
                return None
            return f"'{kind}' can be a type without '{name}'", self._bound_advice(kind, protocol)
        if is_protocol_value(kind):
            return (
                f"Two values of '{kind}' can have different types, which have no '{name}' together",
                "Use a type parameter with a bound, whose values have one type",
            )
        if isinstance(base_type(kind), RecordType):
            if self._layout_derives(kind, protocol) is not None:
                return self._layout_problem(kind, protocol)
            derivable = name in {"add", "subtract", "negate"}
            return None, f"Write `@derive({protocol})` before '{base_type(kind)}'" if derivable else None
        symbol = self._type_symbol(base_type(kind)) if isinstance(base_type(kind), ClassType) else None
        if not isinstance(symbol, ClassSymbol):
            return None, None
        if core_method_root(symbol, name) is not None:
            return self._derived_problem(kind, name)
        declare = f"`{SIGNATURES[name]}`"
        if method_root(symbol, name) is not None:
            note = f"'{symbol.name}.{name}' does not have the signature that the operator calls"
            return note, f"Declare it as {declare}, or call the method"
        return f"'{symbol.name}' has no method '{name}'", f"Declare {declare} in '{symbol.name}'"

    def _calls_arithmetic(self: Any, kind: SemanticType, name: str) -> bool:
        """Report whether an operator on a left operand of this type calls its method."""
        if isinstance(kind, JunctionType):
            return all(self._calls_arithmetic(member, name) for member in kind.members)
        if not isinstance(kind, TypeParameterType) and not isinstance(base_type(kind), (ClassType, RecordType)):
            return False
        return self._arithmetic_problem(kind, name) is None

    def _arithmetic_advice(self: Any, operator: str, kind: SemanticType) -> dict[str, str | None]:
        """Return the note and the help of an operator that its left operand does not have."""
        name = OPERATORS.get(operator)
        if name is None or not isinstance(base_type(kind), (ClassType, RecordType, ProtocolType, TypeParameterType)):
            return {}
        note, advice = self._arithmetic_problem(kind, name) or (None, None)
        return {"note": note, "help": advice}

    def _visit_operator_call(self: Any, node: ASTNode, left: ASTNode) -> ASTNode | None:
        """Analyze `a + b` as `a.add(b)` for a visited left operand that has it. The right one is not visited yet."""
        if node.type != ASTType.BINARY_EXPRESSION or isinstance(node.value, list):
            return None  # The value of a folded sum of literals is the list of its parts.
        name = _OPERATOR_TOKENS.get(node.value)
        if name is None or not self._calls_arithmetic(self._node_type(left), name):
            return None
        return self._visit_method_of_call(node, left, name, arguments=[node.children[1]], visited=True)

    def _visit_negation_call(self: Any, node: ASTNode, operand: ASTNode) -> ASTNode | None:
        """Analyze `-a` as `a.negate()` for a visited operand that has it."""
        if node.value != TokenOperator.MINUS or not self._calls_arithmetic(self._node_type(operand), "negate"):
            return None
        return self._visit_method_of_call(node, operand, "negate", visited=True)

    def _negation_advice(self: Any, node: ASTNode, kind: SemanticType) -> dict[str, str | None]:
        """Return the note and the help of a unary operator that its operand does not have."""
        if node.value != TokenOperator.MINUS:
            return {}
        note, advice = self._arithmetic_problem(kind, "negate") or (None, None)
        return {"note": note, "help": advice}

    # `a += b`.

    def _expand_compound_assignment(self: Any, node: ASTNode, receiver_type: SemanticType | None) -> bool:
        """Turn `a += b` into `a := a + b` when `a` has the method. Tell whether the target is a held field.

        A held field is one whose object `_hold_field_receiver` gave a name, which the new value then reads.
        """
        name = OPERATORS.get(node.token.value[:-1]) if node.token is not None else None
        target = node.children[0]
        if name is None or not node.token.value.endswith("="):
            return False
        kind = self._assigned_type(target, receiver_type)
        if kind is None or not self._calls_arithmetic(kind, name):
            return False
        read = ASTNode(target.type, target.value, deepcopy(target.children), target.token)
        operator = next(token for token, method in _OPERATOR_TOKENS.items() if method == name)
        node.children[1] = ASTNode(ASTType.BINARY_EXPRESSION, operator, [read, node.children[1]], node.token)
        node.token = replace(node.token, type=TokenOperator.WALRUS, value=":=")
        return "junction_receiver_expression" in target.metadata

    def _assigned_type(self: Any, target: ASTNode, receiver_type: SemanticType | None) -> SemanticType | None:
        """Return the type of the target of an assignment before it is analyzed, or None when it has an error."""
        if target.type == ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(str(target.value))
            return symbol.type if isinstance(symbol, VariableSymbol) else None
        if target.type != ASTType.CLASS_MEMBER_ACCESS or not target.children:
            return None
        member = target.children[0]
        symbol = self.current_scope.lookup(str(target.value)) if receiver_type is None else None
        while isinstance(symbol, (ModuleSymbol, ClassSymbol)) and target.value != "self":
            if isinstance(symbol, ModuleSymbol):
                symbol = symbol.members.get(str(member.value))
            else:
                symbol = (self._static_field(symbol, str(member.value)) or (None, None))[1]
            if not member.children:
                return symbol.type if isinstance(symbol, VariableSymbol) else None
            member = member.children[0]
        owner = receiver_type or getattr(symbol, "type", None)
        if isinstance(owner, TypeParameterType):
            owner = self._type_parameter_bound_type(owner.name)
        base = base_type(owner) if owner is not None else None
        holder = self._type_symbol(base) if isinstance(base, (ClassType, ProtocolType)) else None
        name = str(member.value)
        if isinstance(holder, ClassSymbol):
            return self._member_type(holder, owner, name) if self._find_attribute(holder, name) is not None else None
        if not isinstance(holder, ProtocolSymbol) or name not in holder.attributes:
            return None
        arguments = owner.arguments if isinstance(owner, GenericType) else ()
        return self._substitute_type(
            holder.attributes[name].type, dict(zip(holder.type_parameters, arguments, strict=False))
        )

    # `x.add(y)` on a type that has it from the compiler.

    def _visit_arithmetic_method(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode | None:
        if isinstance(kind, (TypeParameterType, UnknownType)) or isinstance(base_type(kind), (ClassType, ProtocolType)):
            return None
        name = str(member.value)
        if "core_operation" not in member.metadata and self._declares_member(kind, name):
            return None
        if self._arithmetic_problem(kind, name) is not None:
            return None
        unary = name == "negate"
        signature = FunctionType(name, () if unary else (kind,), kind, parameter_names=() if unary else ("other",))
        self._visit_member_arguments(member, {} if unary else {"other": kind})
        self._check_call(member, signature, bound=False)
        member.metadata["provided_method"] = kind
        self._record_type(member, kind)
        self._record_type(node, kind)
        return node

    def _provides_arithmetic(self: Any, kind: SemanticType, name: str, signature: FunctionType) -> bool:
        """Report whether a type has the arithmetic method that a protocol requires from the compiler."""
        itself = TypeParameterType("Self")
        return (
            signature.parameter_names == (("self",) if name == "negate" else ("self", "other"))
            and signature.returns == itself
            and all(kind == itself for kind in signature.parameters[1:])
            and self._arithmetic_problem(kind, name) is None
        )

    def _reject_refined_arithmetic(self: Any, kind: SemanticType, bound: ProtocolType, node: ASTNode) -> None:
        """Reject a refinement as a type argument whose operations would give values that nothing checks."""
        if kind.wide is None:
            return
        protocol = self._type_symbol(bound)
        if not isinstance(protocol, ProtocolSymbol):
            return
        self._reject_refined_static(kind, protocol, node)
        if not protocol.methods.keys() & ARITHMETIC:
            return
        self._raise_error(
            f"Type '{kind}' does not conform to protocol '{protocol.name}'",
            node,
            code="E0304",
            note=f"The result of an operation on two values can break the condition of '{kind}'",
            help=f"Use its base type {kind.wide} as the type argument",
        )


__all__ = ["ArithmeticAnalyzerMixin"]
