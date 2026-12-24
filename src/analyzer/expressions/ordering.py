"""The order of values: what `<`, `<=`, `>`, `>=`, `min`, `max`, `list.sort` and `x.compare(y)` accept.

Numbers, characters and strings have an order, and so has a tuple of values that have one. A class gives its own with
`compare`, and a record or an enum with `@derive(Comparable)`. `_binary_result` in `core.py` is the one place that decides which rule an operator follows.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.core_methods import SIGNATURES, core_signature
from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.expressions.equality import signature_problem
from src.analyzer.expressions.text import base_type
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.types import (
    INT32,
    ORDERED_TYPES,
    EnumType,
    FunctionType,
    RecordType,
    SemanticType,
    TupleType,
    TypeParameterType,
)
from src.parser.schema import ASTNode

ORDER_OPERATORS = {"<", "<=", ">", ">="}
_DECLARE = f"Declare `{SIGNATURES['compare']}`"
# Why a type has no order, and how to change that.
_Problem = tuple[str | None, str | None]


class OrderAnalyzerMixin:
    """Check the types that an operation puts in order."""

    def _order_problem(self: Any, kind: SemanticType) -> _Problem | None:
        """Say why the values of a type have no order, or return None when they have one."""
        kind = kind.wide or kind  # A refinement has the order of its base type.
        if kind in ORDERED_TYPES:
            return None
        if isinstance(kind, TupleType):
            return next((problem for part in kind.elements if (problem := self._order_problem(part))), None)
        if isinstance(kind, TypeParameterType) and self._writing_derived:
            return None
        if (layout := self._layout_derives(kind)) is not None:
            if (kind, "compare") in self._derived_checks or id(layout) in self._failed_derives:
                return None  # A type that contains itself has no more parts to check, and a failed one is reported.
            self._derived_checks.add((kind, "compare"))
            try:
                parts = map(self._order_problem, self._layout_fields(kind))
                return next((problem for problem in parts if problem is not None), None)
            finally:
                self._derived_checks.discard((kind, "compare"))
        if isinstance(kind, TypeParameterType):
            bound = self._type_parameter_bound_type(kind.name)
            protocol = self._type_symbol(base_type(bound)) if bound is not None else None
            if isinstance(protocol, ProtocolSymbol) and core_signature(protocol.methods.get("compare")):
                return None
            return f"'{kind}' can be a type without an order", f"Declare it as [{kind}: Comparable]"
        if is_protocol_value(kind):
            return (
                f"Two values of '{kind}' can have different types, which have no order together",
                "Use a type parameter with a bound, whose values have one type",
            )
        symbol = self._type_symbol(base_type(kind)) if hasattr(base_type(kind), "name") else None
        if not isinstance(symbol, ClassSymbol):
            base = base_type(kind)
            derives = isinstance(base, RecordType) or isinstance(kind, EnumType)
            return None, f"Write `@derive(Comparable)` before '{base}'" if derives else None
        if (problem := signature_problem(symbol, "compare")) is not None:
            return problem, f"{_DECLARE}, or compare with a method of another name"
        if self._find_method(symbol, "compare") is None:
            return f"'{symbol.name}' has no method 'compare'", f"{_DECLARE} in '{symbol.name}'"
        return self._derived_problem(kind, "compare")

    def _require_order(self: Any, kind: SemanticType, node: ASTNode, message: str, code: str = "E0300") -> None:
        if (problem := self._order_problem(kind)) is not None:
            note, help_text = problem
            self._raise_error(message, node, TypeMismatchError, code=code, note=note, help=help_text)

    def _provides_order(self: Any, kind: SemanticType, signature: FunctionType) -> bool:
        """Report whether the operation of a built-in type is the `compare` that a protocol requires."""
        return (
            signature.parameter_names == ("self", "other")
            and signature.parameters[1] == TypeParameterType("Self")
            and signature.returns == INT32
            and self._order_problem(kind) is None
        )
