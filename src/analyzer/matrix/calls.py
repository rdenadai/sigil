"""Type arguments of the `std.matrix` functions that create a matrix.

Their element type is the one written in the call, else the expected one, else `float64`. It never comes from the
arguments: `matrix.full([2], 1)` is a `Matrix[float64]`, as `m![1, 1]` is.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.matrix.elements import nested_matrix_problem
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    CollectionType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.parser.schema import ASTNode, ASTType

_CONSTRUCTORS = {
    qualified_codegen_name("std.matrix", name): name
    for name in ("from_nested", "from_rows", "scalar", "zeros", "ones", "full")
}
# These have a second type parameter for the values that they read. A call never writes it.
_NESTED = {"from_nested", "from_rows"}
# The position of the argument that becomes an element.
_ELEMENT_ARGUMENTS = {"scalar": 0, "full": 1}


def _written(kind: SemanticType, node: ASTNode) -> ASTNode:
    """Return a type argument as if the source had it."""
    return ASTNode(type=ASTType.IDENTIFIER, value=kind, token=node.token)


def _source_argument(node: ASTNode) -> ASTNode | None:
    if len(node.children) != 1:
        return None
    argument = node.children[0]
    return argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument


def _typed_literal_depth(node: ASTNode, *, floating: bool) -> int:
    """Return the depth of a nested list literal that takes its numbers from the element type, or 0 for another value.

    An empty one has no type of its own. Float literals are read in the element type, so a float64 matrix does not
    round them to float32 first; integers alone keep their type, and the program checks each of them.
    """
    depth, level, floats = 0, [node], False
    while all(part.type == ASTType.LIST_LITERAL for part in level) and level:
        depth, level = depth + 1, [child for part in level for child in part.children]
    for leaf in level:
        while leaf.type == ASTType.UNARY_EXPRESSION and len(leaf.children) == 1:
            leaf = leaf.children[0]
        if leaf.type == ASTType.FLOAT_LITERAL:
            floats = True
        elif signed_integer_literal(leaf) is None:
            return 0
    return depth if floats and floating or not level else 0


class MatrixCallAnalyzerMixin:
    def _begin_matrix_call(self: Any, node: ASTNode, symbol: object) -> str | None:
        """Choose the element type before the arguments are visited. Return the name of a matrix constructor."""
        name = _CONSTRUCTORS.get(getattr(symbol, "codegen_name", None) or "")
        if name is None:
            return None
        written = node.metadata.setdefault("written_matrix_element", node.metadata.get("type_arguments", ()))
        if len(written) > 1:
            self._raise_error(
                f"Function '{node.value}' expects 1 type argument(s), got {len(written)}", node, code="E0372"
            )
        if written:
            element = written[0]
        else:
            expected = self._expected_expression_type
            element = _written(
                self._known_matrix_element(expected.success if isinstance(expected, ResultType) else expected)
                or FLOAT64,
                node,
            )
        node.metadata["type_arguments"] = (element,)
        source = _source_argument(node) if name in _NESTED else None
        kind = self._type_from_ast(element)
        if source is not None and (depth := _typed_literal_depth(source, floating=kind in {FLOAT32, FLOAT64})):
            for _ in range(depth if name == "from_nested" else depth - 2):
                kind = CollectionType("list", kind)
            node.metadata["type_arguments"] = (element, _written(kind, node))
        return name

    def _end_matrix_call(self: Any, node: ASTNode, name: str) -> None:
        """Check the arguments against the element type, and find what a nested source holds."""
        element = self._type_from_ast(node.metadata["type_arguments"][0])
        position = _ELEMENT_ARGUMENTS.get(name)
        if position is not None:
            self._check_matrix_value(node, position, "value", element)
        source = _source_argument(node) if name in _NESTED else None
        if source is None:
            return
        kind = self._node_type(source)
        self._require_known(kind)
        self._check_matrix_source(name, element, kind, source)
        node.metadata["matrix_source"] = name, element, kind
        values = kind if name == "from_nested" else kind.element.element
        node.metadata["type_arguments"] = (node.metadata["type_arguments"][0], _written(values, node))

    def _check_matrix_source(self: Any, name: str, element: SemanticType, kind: SemanticType, node: ASTNode) -> None:
        if isinstance(element, (TypeParameterType, UnknownType)):
            return  # A generic body is checked for each specialization, and an unknown type has its own error.
        problem = nested_matrix_problem(element, kind, rows=name == "from_rows")
        if problem is not None:
            message, help_text = problem
            self._raise_error(f"matrix.{name} {message}", node, TypeMismatchError, code="E0307", help=help_text)
