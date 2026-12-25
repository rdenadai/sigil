"""Signatures of the methods of a matrix.

The type of `to_array` and `to_nested` holds the lengths or the depth of the result, which only the program that asks
for them knows, so it comes from the expected type.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.matrix.elements import matrix_quotient_element, split_nested
from src.analyzer.schema import TypeMismatchError
from src.analyzer.standard import MATRIX_ERROR
from src.analyzer.types import (
    BOOL,
    FLOAT32,
    FLOAT64,
    INT64,
    MATRIX_ELEMENTS,
    NONE,
    STRING,
    UNKNOWN,
    ArrayType,
    CollectionType,
    FunctionType,
    MatrixType,
    OptionType,
    ResultType,
    SemanticType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType

# A matrix has no `len`: it could mean the first dimension, as in NumPy, or the number of elements.
MATRIX_LENGTH_HELP = "Use `m.size()` for the number of elements, or `m.shape()` for the dimensions"
INDICES = CollectionType("list", INT64)
# In the order of `reduction` in src/runtime/matrix/reduce.c.
MATRIX_REDUCTIONS = ("sum", "prod", "min", "max", "mean", "argmin", "argmax", "all", "any")
# In the order of FUNCTIONS in src/runtime/matrix/map.c.
MATRIX_FUNCTIONS = tuple(
    "sqrt exp expm1 log log1p log2 log10 sin cos tan asin acos atan floor ceil trunc round".split()
)
MATRIX_SPREADS = ("var", "std")
MATRIX_QUANTILES = ("median", "quantile")
# Methods that need no axis: what a call can give, in order. The result is one element without the axis.
_OPTIONAL = {**dict.fromkeys(MATRIX_SPREADS, ("axis", "ddof")), "median": ("axis",), "quantile": ("part", "axis")}
_ORDERED = ("cumsum", "cumprod", "sort")  # these keep the shape, along one axis
_MASKS = {"all", "any", "both", "either", "negated"}
_FLOATS = {"pow", *MATRIX_FUNCTIONS}
_NUMBERS = {
    "negate",
    "abs",
    "matmul",
    "clip",
    "argsort",
    "unique",
    "searchsorted",
    *_ORDERED,
    *_OPTIONAL,
    *MATRIX_REDUCTIONS,
} - _MASKS
# What the elements of a matrix can be, for the methods and functions that do not take every type.
_ACCEPTED = {
    "numbers": tuple(element for element in MATRIX_ELEMENTS if element != BOOL),
    "floats": (FLOAT32, FLOAT64),
    "a mask": (BOOL,),
}
_NEEDS = {"numbers": _NUMBERS, "floats": _FLOATS, "a mask": _MASKS}
_HELP = {
    "numbers": "Use a matrix with a written numeric element type",
    "floats": "Convert the matrix first, as in `try m.convert[float64]()`",
    "a mask": "Compare the elements first, as in `matrix.greater(m, 0)`",
}
TARGETED = {"to_array", "to_nested"}
# The arguments that become an element, or meet every element.
_ELEMENT_PARAMETERS = {"set": {"value": 1}, "clip": {"lower": 0, "upper": 1}, "pow": {"exponent": 0}}


def matrix_reduction_element(name: str, element: SemanticType) -> SemanticType:
    """Return the type of one result of a reduction."""
    if name in {"argmin", "argmax"}:
        return INT64
    return matrix_quotient_element(element) if name == "mean" else element


def matrix_methods(receiver: MatrixType) -> dict[str, FunctionType]:
    element = receiver.element
    flat = CollectionType("list", element)
    signatures: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "rank": ({}, INT64),
        "shape": ({}, INDICES),
        "size": ({}, INT64),
        "dtype": ({}, STRING),
        "get": ({"indices": INDICES}, element),
        "set": ({"indices": INDICES, "value": element}, NONE),
        "copy": ({}, receiver),
        "negate": ({}, receiver),
        "abs": ({}, receiver),
        "transpose": ({}, receiver),
        "matmul": ({"other": receiver}, receiver),
        "clip": ({"lower": element, "upper": element}, receiver),
        "pow": ({"exponent": element}, receiver),
        "both": ({"other": receiver}, receiver),
        "either": ({"other": receiver}, receiver),
        "negated": ({}, receiver),
        "reshape": ({"shape": INDICES}, receiver),
        "permute_axes": ({"axes": INDICES}, receiver),
        "squeeze": ({"axis": INT64}, receiver),
        "expand_dims": ({"axis": INT64}, receiver),
        "flip": ({"axis": INT64}, receiver),
        "repeat": ({"count": INT64, "axis": INT64}, receiver),
        "diagonal": ({}, receiver),
        "unique": ({}, receiver),
        "nonzero": ({}, MatrixType(INT64)),
        "searchsorted": ({"values": receiver}, MatrixType(INT64)),
        "argsort": ({"axis": INT64}, MatrixType(INT64)),
        **dict.fromkeys(MATRIX_FUNCTIONS, ({}, receiver)),
        **dict.fromkeys(_ORDERED, ({"axis": INT64}, receiver)),
        **dict.fromkeys(("median", *MATRIX_SPREADS), ({}, matrix_quotient_element(element))),
        "quantile": ({"part": FLOAT64}, matrix_quotient_element(element)),
        "convert": ({}, ResultType(UNKNOWN, MATRIX_ERROR)),
        **{name: ({}, matrix_reduction_element(name, element)) for name in MATRIX_REDUCTIONS},
        "to_list": ({}, ResultType(flat, MATRIX_ERROR)),
        "to_flat_list": ({}, ResultType(flat, MATRIX_ERROR)),
        "to_rows": ({}, ResultType(CollectionType("list", flat), MATRIX_ERROR)),
        "to_array": ({}, ResultType(UNKNOWN, MATRIX_ERROR)),
        "to_nested": ({}, ResultType(UNKNOWN, MATRIX_ERROR)),
    }
    return {
        name: FunctionType(f"matrix.{name}", tuple(parameters.values()), returns, parameter_names=tuple(parameters))
        for name, (parameters, returns) in signatures.items()
    }


def converts_to_expected(node: ASTNode) -> bool:
    """Tell whether a value is a conversion of a matrix that needs the type that its place expects."""
    while node.type in {ASTType.TRY_EXPRESSION, ASTType.NAMED_ARGUMENT, ASTType.CLASS_MEMBER_ACCESS}:
        if not node.children:
            return False
        node = node.children[0]
    return node.type == ASTType.CALL_EXPRESSION and node.value in TARGETED


def _target(expected: SemanticType | None, name: str) -> SemanticType | None:
    """Return the collection inside an expected type, when it names one."""
    while isinstance(expected, (OptionType, ResultType)):
        expected = expected.inner if isinstance(expected, OptionType) else expected.success
    kinds = expected.members if isinstance(expected, UnionType) else (expected,)
    found = [
        kind
        for kind in kinds
        if isinstance(kind, ArrayType) or name == "to_nested" and isinstance(kind, CollectionType)
    ]
    return found[0] if len(found) == 1 else None


class MatrixTargetAnalyzerMixin:
    def _matrix_signature(self: Any, member: ASTNode, receiver: MatrixType, signature: FunctionType) -> FunctionType:
        """Complete the signature of a method that depends on its arguments or its place."""
        name = str(member.value)
        needs = next((need for need, names in _NEEDS.items() if name in names), None)
        self._check_matrix_elements(member, name, needs, receiver.element)
        if name in TARGETED:
            return self._matrix_target_signature(member, receiver)
        if name == "convert":
            return self._matrix_convert_signature(member, receiver)
        if name in _OPTIONAL and member.children:
            positional = sum(child.type != ASTType.NAMED_ARGUMENT for child in member.children)
            named = {child.value for child in member.children if child.type == ASTType.NAMED_ARGUMENT}
            given = tuple(part for index, part in enumerate(_OPTIONAL[name]) if index < positional or part in named)
            if name == "quantile" and "part" not in given:
                given = ("part", *given)  # The check of the call reports it.
            member.metadata["matrix_parts"] = given
            returns = MatrixType(signature.returns) if "axis" in given else signature.returns
            types = tuple(FLOAT64 if part == "part" else INT64 for part in given)
            return FunctionType(signature.name, types, returns, parameter_names=given)
        if name in MATRIX_REDUCTIONS and member.children:
            # An axis keeps its place with the length 1, so the result is a matrix.
            return FunctionType(signature.name, (INT64,), MatrixType(signature.returns), parameter_names=("axis",))
        return signature

    def _check_matrix_arguments(self: Any, node: ASTNode, member: ASTNode, receiver: MatrixType) -> None:
        """Hold the numbers of a call to the rule of a literal, and check a product of two shapes that are written."""
        for name, position in _ELEMENT_PARAMETERS.get(str(member.value), {}).items():
            self._check_matrix_value(member, position, name, receiver.element)
        written = node.metadata.get("junction_receiver_expression")
        if member.value == "matmul" and written is not None and len(member.children) == 1:
            other = member.children[0]
            other = other.children[0] if other.type == ASTType.NAMED_ARGUMENT else other
            self._check_known_shapes(member, [written, other], product=True)

    def _check_matrix_elements(self: Any, node: ASTNode, name: str, needs: str | None, element: SemanticType) -> None:
        """Reject elements that an operation cannot use, and a type parameter, which can still be one of them."""
        if needs is not None and element not in _ACCEPTED[needs]:
            self._raise_error(
                f"matrix.{name} needs {needs}, not {MatrixType(element)}",
                node,
                TypeMismatchError,
                code="E0300",
                help=_HELP[needs],
            )

    def _matrix_convert_signature(self: Any, member: ASTNode, receiver: MatrixType) -> FunctionType:
        written = member.metadata.get("type_arguments", ())
        if len(written) != 1:
            self._raise_error(
                "matrix.convert needs the new element type",
                member,
                code="E0372",
                help="Write it in brackets, as in `try m.convert[float64]()`",
            )
        element = self._type_from_ast(written[0])
        if element not in MATRIX_ELEMENTS or element == BOOL != receiver.element:
            self._raise_error(
                f"matrix.convert cannot turn {receiver.element} into {element}",
                member,
                TypeMismatchError,
                code="E0307",
                help="Use `matrix.not_equal(m, 0)` for a mask of numbers"
                if element == BOOL
                else f"The element types of a matrix are {', '.join(map(str, MATRIX_ELEMENTS))}",
            )
        returns = ResultType(MatrixType(element), MATRIX_ERROR)
        return FunctionType("matrix.convert", (), returns, parameter_names=())

    def _matrix_target_signature(self: Any, member: ASTNode, receiver: MatrixType) -> FunctionType:
        """Give `to_array` or `to_nested` the type that its place expects."""
        name = str(member.value)
        element = receiver.element
        shape = "array[{}, 3]" if name == "to_array" else "list[list[{}]]"
        example = f"`let values: {shape.format(element)} = try m.{name}()`"
        target = _target(self._expected_expression_type, name)
        if target is None:
            return self._raise_error(
                f"matrix.{name} needs an expected type",
                member,
                code="E0373",
                help=f"Declare the type of the result, as in {example}",
            )
        levels, leaf = split_nested(target)
        if name == "to_array" and not all(isinstance(level, ArrayType) for level in levels):
            self._raise_error(
                f"matrix.to_array gives arrays, not {target}",
                member,
                TypeMismatchError,
                code="E0307",
                help="Use `to_nested` for a type that has lists in it",
            )
        if not levels or leaf != element:
            self._raise_error(
                f"matrix.{name} gives values of type {element}, not {target}",
                member,
                TypeMismatchError,
                code="E0307",
                help=f"Declare the element type of the matrix, as in {example}",
            )
        returns = ResultType(target, MATRIX_ERROR)
        return FunctionType(f"matrix.{name}", (), returns, parameter_names=())
