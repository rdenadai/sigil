"""Type arguments of the `std.matrix` functions that create a matrix.

Their element type is the one written in the call, else the expected one, else `float64`. It never comes from the
arguments: `matrix.full([2], 1)` is a `Matrix[float64]`, as `m![1, 1]` is.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.matrix.elements import matrix_source_problem
from src.analyzer.matrix.operators import matrix_quotient_element
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    BOOL,
    FLOAT32,
    FLOAT64,
    ArrayType,
    CollectionType,
    MatrixType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.parser.schema import ASTNode, ASTType

# These have a second type parameter for the values that they read. A call never writes it.
_SOURCES = {
    "from_nested": "values",
    "from_rows": "rows",
    "from_list": "values",
    "from_array": "values",
    "from_flat": "values",
}
_CONSTRUCTORS = {
    qualified_codegen_name("std.matrix", name): name
    for name in (*_SOURCES, "scalar", "zeros", "ones", "full", "full_like")
}
# These take two matrices of numbers.
_ARITHMETIC = {qualified_codegen_name("std.matrix", name): name for name in ("add", "subtract", "multiply", "divide")}
_LISTS = {ASTType.LIST_LITERAL, ASTType.ARRAY_LITERAL}
# The position of the argument that becomes an element.
_ELEMENT_ARGUMENTS = {"scalar": 0, "full": 1, "full_like": 1}


def _written(kind: SemanticType, node: ASTNode) -> ASTNode:
    """Return a type argument as if the source had it."""
    return ASTNode(type=ASTType.IDENTIFIER, value=kind, token=node.token)


def _argument(node: ASTNode, position: int, name: str) -> ASTNode | None:
    for index, argument in enumerate(node.children):
        if argument.type == ASTType.NAMED_ARGUMENT:
            if argument.value == name:
                return argument.children[0]
        elif index == position:
            return argument
    return None


def _source_argument(node: ASTNode, name: str) -> ASTNode | None:
    """Return the values that a call reads, for the functions that read any."""
    return _argument(node, 0, _SOURCES[name]) if name in _SOURCES else None


def _takes_element_type(node: ASTNode, element: SemanticType) -> bool:
    """Tell whether a nested literal takes its numbers from the element type.

    An empty one has no type of its own. Float literals are read in the element type, so a float64 matrix does not
    round them to float32 first; integers alone keep their type, and the program checks each of them.
    """
    level, floats = [node], False
    while level and all(part.type in _LISTS for part in level):
        level = [child for part in level for child in part.children]
    for leaf in level:
        while leaf.type == ASTType.UNARY_EXPRESSION and len(leaf.children) == 1:
            leaf = leaf.children[0]
        if leaf.type == ASTType.FLOAT_LITERAL:
            floats = True
        elif signed_integer_literal(leaf) is None:
            return False
    return not level or floats and element in {FLOAT32, FLOAT64}


def _typed_literal(node: ASTNode, element: SemanticType) -> SemanticType | None:
    """Return the type of a nested literal whose numbers have type ``element``, or None when it is not one."""
    if node.type not in _LISTS:
        return None
    inner = _typed_literal(node.children[0], element) if node.children else None
    if node.type == ASTType.ARRAY_LITERAL:
        return ArrayType(inner or element, len(node.children))
    return CollectionType("list", inner or element)


class MatrixCallAnalyzerMixin:
    def _begin_matrix_call(self: Any, node: ASTNode, symbol: object) -> str | None:
        """Choose the element type before the arguments are visited. Return the name of the function."""
        codegen_name = getattr(symbol, "codegen_name", None) or ""
        name = _CONSTRUCTORS.get(codegen_name)
        if name is None and (name := _ARITHMETIC.get(codegen_name)) is not None:
            # A matrix with a name decides, so a literal takes its type instead of conflicting with it.
            operands = (self._matrix_variable_element(_argument(node, *place)) for place in ((0, "a"), (1, "b")))
            element = next(filter(None, operands), None)
            if element is not None and not node.metadata.get("type_arguments"):
                node.metadata["type_arguments"] = (_written(element, node),)
                node.metadata["written_matrix_element"] = ()
        if name in _ARITHMETIC.values() or name is None:
            return name
        written = node.metadata.setdefault("written_matrix_element", node.metadata.get("type_arguments", ()))
        if len(written) > 1:
            self._raise_error(
                f"Function '{node.value}' expects 1 type argument(s), got {len(written)}", node, code="E0372"
            )
        if written:
            element = written[0]
        elif name == "full_like":
            # The matrix decides, so a literal value takes its type instead of conflicting with it.
            like = self._matrix_variable_element(_argument(node, 0, "m"))
            if like is None:
                return None
            element = _written(like, node)
        else:
            expected = self._expected_expression_type
            element = _written(
                self._known_matrix_element(expected.success if isinstance(expected, ResultType) else expected)
                or FLOAT64,
                node,
            )
        node.metadata["type_arguments"] = (element,)
        source = _source_argument(node, name)
        if source is not None:
            kind = self._type_from_ast(element)
            values = _typed_literal(source, kind) if _takes_element_type(source, kind) else None
            if values is not None:
                node.metadata["type_arguments"] = (element, _written(values, node))
        return name

    def _matrix_variable_element(self: Any, node: ASTNode | None) -> SemanticType | None:
        """Return the element type of an argument that is the name of a matrix, without a visit."""
        symbol = self.current_scope.lookup(node.value) if node and node.type == ASTType.IDENTIFIER else None
        kind = getattr(symbol, "type", None)
        return kind.element if isinstance(kind, MatrixType) else None

    def _end_matrix_call(self: Any, node: ASTNode, name: str) -> None:
        """Check the arguments against the element type, and find what a nested source holds."""
        if name in _ARITHMETIC.values():
            return self._end_matrix_arithmetic(node, name)
        element = self._type_from_ast(node.metadata["type_arguments"][0])
        position = _ELEMENT_ARGUMENTS.get(name)
        if position is not None:
            self._check_matrix_value(node, position, "value", element)
        source = _source_argument(node, name)
        if source is None:
            return
        kind = self._node_type(source)
        self._require_known(kind)
        self._check_matrix_source(name, element, kind, source)
        node.metadata["matrix_source"] = name, element, kind
        node.metadata["type_arguments"] = (node.metadata["type_arguments"][0], _written(kind, node))

    def _end_matrix_arithmetic(self: Any, node: ASTNode, name: str) -> None:
        """Reject operands without numbers, and give `divide` the element type of its result."""
        written = node.metadata.setdefault("written_matrix_element", node.metadata.get("type_arguments", ()))
        operand = _argument(node, 0, "a")
        kind = self._node_type(operand) if operand is not None else None
        if not isinstance(kind, MatrixType):
            return  # The check of the call reports it.
        if kind.element == BOOL or isinstance(kind.element, TypeParameterType):
            self._raise_error(
                f"matrix.{name} needs numbers, not {kind}",
                operand,
                TypeMismatchError,
                code="E0300",
                help="Use a matrix with a written numeric element type",
            )
        if name == "divide":
            if len(written) > 1:
                self._raise_error(
                    f"Function '{node.value}' expects 1 type argument(s), got {len(written)}", node, code="E0372"
                )
            element = self._type_from_ast(written[0]) if written else kind.element
            node.metadata["type_arguments"] = (
                _written(element, node),
                _written(matrix_quotient_element(element), node),
            )

    def _check_matrix_source(self: Any, name: str, element: SemanticType, kind: SemanticType, node: ASTNode) -> None:
        if isinstance(element, (TypeParameterType, UnknownType)):
            return  # A generic body is checked for each specialization, and an unknown type has its own error.
        problem = matrix_source_problem(name, element, kind)
        if problem is not None:
            message, help_text = problem
            self._raise_error(f"matrix.{name} {message}", node, TypeMismatchError, code="E0307", help=help_text)
