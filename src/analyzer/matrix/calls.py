"""Type arguments of the `std.numbers.matrix` functions that create a matrix.

Their element type is the one written in the call, else the expected one, else `float64`. It never comes from the
arguments: `matrix.full([2], 1)` is a `Matrix[float64]`, as `m![1, 1]` is.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.literal_operands import is_literal_operand
from src.analyzer.matrix.elements import matrix_quotient_element, matrix_source_problem
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    MATRIX_ELEMENTS,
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
    qualified_codegen_name("std.numbers.matrix", name): name
    for name in (*_SOURCES, "scalar", "zeros", "ones", "full", "full_like", "arange", "linspace", "eye")
}
# What the functions on existing matrices need from the elements.
_NEEDS = {
    **dict.fromkeys(("add", "subtract", "multiply", "divide", "matmul", "minimum", "maximum"), "numbers"),
    **dict.fromkeys(("less", "less_equal", "greater", "greater_equal"), "numbers"),
    **dict.fromkeys(("atan2", "isclose", "is_nan", "is_finite"), "floats"),
    **dict.fromkeys(("equal", "not_equal", "where")),
}
_OPERATIONS = {qualified_codegen_name("std.numbers.matrix", name): name for name in _NEEDS}
# These return a matrix of the element type that they take.
_KEEPS_ELEMENT = {"add", "subtract", "multiply", "matmul", "minimum", "maximum", "atan2", "where"}
# The names of the matrices, where they are not `a` and `b`.
_OPERANDS = {"where": ("mask", "when_true", "when_false"), "atan2": ("y", "x"), "is_nan": ("m",), "is_finite": ("m",)}
# These take a list of matrices.
_JOINS = {qualified_codegen_name("std.numbers.matrix", name): name for name in ("concatenate", "stack")}
_LISTS = {ASTType.LIST_LITERAL, ASTType.ARRAY_LITERAL}
# The positions of the arguments that become elements.
_ELEMENT_ARGUMENTS = {
    "scalar": {"value": 0},
    "full": {"value": 1},
    "full_like": {"value": 1},
    "arange": {"start": 0, "stop": 1, "step": 2},
    "linspace": {"start": 0, "stop": 1},
}
_CREATED = {"arange": "numbers", "linspace": "floats"}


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


def _operands(node: ASTNode, name: str) -> list[ASTNode] | None:
    """Return the matrices and numbers of a call, or None when one is missing."""
    found = [_argument(node, position, part) for position, part in enumerate(_OPERANDS.get(name, ("a", "b")))]
    operands = [operand for operand in found if operand is not None]
    return operands if len(operands) == len(found) else None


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
        if codegen_name in _JOINS:
            self._begin_matrix_join(node)
            return None
        if name is None:
            return _OPERATIONS.get(codegen_name)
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

    def _begin_matrix_join(self: Any, node: ASTNode) -> None:
        """Choose the element type of a written list with literal matrices, which have none of their own."""
        source = _argument(node, 0, "matrices")
        if node.metadata.get("type_arguments") or source is None or source.type != ASTType.LIST_LITERAL:
            return
        if any(child.type == ASTType.MATRIX_LITERAL for child in source.children):
            named = [self._matrix_variable_element(child) for child in source.children]
            element = next((kind for kind in named if kind is not None), None)
            element = element or self._known_matrix_element(self._expected_expression_type)
            if element is not None:
                node.metadata["type_arguments"] = (_written(element, node),)

    def _matrix_variable_element(self: Any, node: ASTNode | None) -> SemanticType | None:
        """Return the element type of an argument that is the name of a matrix, without a visit."""
        symbol = self.current_scope.lookup(node.value) if node and node.type == ASTType.IDENTIFIER else None
        kind = getattr(symbol, "type", None)
        return kind.element if isinstance(kind, MatrixType) else None

    def _end_matrix_call(self: Any, node: ASTNode, name: str) -> None:
        """Check the arguments against the element type, and find what a nested source holds."""
        if name in _OPERATIONS.values():
            return self._end_matrix_operation(node, name)
        element = self._type_from_ast(node.metadata["type_arguments"][0])
        self._check_matrix_elements(node, name, _CREATED.get(name), element)
        for parameter, position in _ELEMENT_ARGUMENTS.get(name, {}).items():
            self._check_matrix_value(node, position, parameter, element)
        source = _source_argument(node, name)
        if source is None:
            return
        kind = self._node_type(source)
        self._require_known(kind)
        self._check_matrix_source(name, element, kind, source)
        node.metadata["matrix_source"] = name, element, kind
        node.metadata["type_arguments"] = (node.metadata["type_arguments"][0], _written(kind, node))

    def _end_matrix_operation(self: Any, node: ASTNode, name: str) -> None:
        """Give literals and numbers the element type of the matrices, and check that the elements fit the function."""
        written = node.metadata.setdefault("written_matrix_element", node.metadata.get("type_arguments", ()))
        if len(written) > 1:
            self._raise_error(
                f"Function '{node.value}' expects 1 type argument(s), got {len(written)}", node, code="E0372"
            )
        operands = _operands(node, name)
        if operands is None:
            return  # The check of the call reports it.
        if name == "where":
            operands = operands[1:]
        kinds = [self._node_type(operand) for operand in operands]
        element = self._type_from_ast(written[0]) if written else self._operand_element(name, operands, kinds)
        if element is None:
            return
        self._check_matrix_elements(operands[0], name, _NEEDS[name], element)
        for operand, kind in zip(operands, kinds, strict=True):
            if operand.type == ASTType.MATRIX_LITERAL:
                self._retype_matrix_literal(operand, MatrixType(element))
            elif kind in MATRIX_ELEMENTS and name != "matmul":
                self._wrap_matrix_scalar(node, operand, kind, element)
        self._check_known_shapes(node, _operands(node, name), product=name == "matmul")
        results = (matrix_quotient_element(element),) if name == "divide" else ()
        results = (element,) if name == "matmul" else results
        node.metadata["type_arguments"] = tuple(_written(kind, node) for kind in (element, *results))

    def _operand_element(
        self: Any, name: str, operands: list[ASTNode], kinds: list[SemanticType]
    ) -> SemanticType | None:
        """Choose the element type: from a matrix, else what the place expects, else from a literal matrix."""
        pairs = list(zip(operands, kinds, strict=True))
        matrices = [kind.element for node, kind in pairs if isinstance(kind, MatrixType)]
        for node, kind in pairs:
            if isinstance(kind, MatrixType) and node.type != ASTType.MATRIX_LITERAL:
                return kind.element
        if not matrices and (name != "where" or any(kind not in MATRIX_ELEMENTS for kind in kinds)):
            return None
        expected = self._expected_expression_type if name in _KEEPS_ELEMENT else None
        known = self._known_matrix_element(expected.success if isinstance(expected, ResultType) else expected)
        numbers = [kind for node, kind in pairs if not isinstance(kind, MatrixType) and not is_literal_operand(node)]
        return known or next(iter((*matrices, *numbers)), FLOAT64)

    def _wrap_matrix_scalar(
        self: Any, call: ASTNode, operand: ASTNode, kind: SemanticType, element: SemanticType
    ) -> None:
        """Put a number into a matrix without an axis, which broadcasts to every shape."""
        if kind != element and not is_literal_operand(operand):
            self._raise_error(
                f"Cannot use {kind} with {MatrixType(element)}",
                operand,
                TypeMismatchError,
                code="E0300",
                help=f"Convert it explicitly, as in `{element}(value)`",
            )
        scalar = ASTNode(type=ASTType.MATRIX_LITERAL, value=[], children=[operand], token=operand.token)
        self._type_matrix_literal(scalar, element)
        for index, child in enumerate(call.children):
            if child is operand:
                call.children[index] = scalar
            elif child.type == ASTType.NAMED_ARGUMENT and child.children[0] is operand:
                child.children[0] = scalar
                self._record_type(child, MatrixType(element))

    def _check_matrix_source(self: Any, name: str, element: SemanticType, kind: SemanticType, node: ASTNode) -> None:
        if isinstance(element, (TypeParameterType, UnknownType)):
            return  # A generic body is checked for each specialization, and an unknown type has its own error.
        problem = matrix_source_problem(name, element, kind)
        if problem is not None:
            message, help_text = problem
            self._raise_error(f"matrix.{name} {message}", node, TypeMismatchError, code="E0307", help=help_text)
