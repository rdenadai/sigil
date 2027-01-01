"""Natives of std.numbers, and the results of its functions that depend on the types of the arguments."""

from __future__ import annotations

from collections.abc import Sequence

from src.analyzer.standard.shared import BYTES, INDICES, Names, Natives, T
from src.analyzer.symbols import module_codegen_prefix, qualified_codegen_name
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    BOOL,
    FLOAT32,
    FLOAT64,
    INT32,
    INT64,
    STRING,
    CollectionType,
    FunctionType,
    JunctionType,
    MatrixType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnionType,
    UnknownType,
)

RANDOM_ERROR = RecordType(qualified_codegen_name("std.numbers.random", "RandomError"))
MATRIX_ERROR = RecordType(qualified_codegen_name("std.numbers.matrix", "MatrixError"))
# The functions of these modules compute in float64. A list[int64] would become a list[float64] and lose the last digits
# of large values, so they refuse it.
FLOAT_MODULES = tuple(
    module_codegen_prefix(module)
    for module in ("std.numbers.stats", "std.numbers.series", "std.numbers.linalg", "std.numbers.cluster")
)
# These functions return a Union, and each names the parameters that decide which member a call gets.
_DECIDED_BY = {
    qualified_codegen_name(module, name): parameters
    for module, name, *parameters in (
        ("std.numbers.series", "interpolate", "at"),
        ("std.numbers.series", "differences", "values"),
        ("std.numbers.series", "moving_average", "values"),
        ("std.numbers.series", "convolve", "values"),
        ("std.numbers.series", "correlate", "values"),
        ("std.numbers.linalg", "solve", "a", "b"),
        ("std.numbers.linalg", "least_squares", "a", "b"),
        ("std.numbers.linalg", "inverse", "a"),
    )
}
_V = TypeParameterType("V")
_MATRIX_RESULT = ResultType(MatrixType(T), MATRIX_ERROR)

FUNCTIONS: Natives = {
    "std.numbers.stats": {
        "sorted_quantile": ({"ordered": MatrixType(FLOAT64), "part": FLOAT64}, FLOAT64, "sigil_matrix_sorted_quantile"),
    },
    # The matrix kernels take the numbers of their types; see src/codegen/matrix/natives.py.
    "std.numbers.matrix": {
        "create": ({"operation": STRING, "shape": INDICES, "fill": INT32}, MatrixType(T), "sigil_matrix_create"),
        "fill": ({"operation": STRING, "shape": INDICES, "value": T}, MatrixType(T), "sigil_matrix_fill"),
        "sequence": ({"start": T, "stop": T, "step": T}, MatrixType(T), "sigil_matrix_arange"),
        "spaced": ({"start": T, "stop": T, "count": INT64}, MatrixType(T), "sigil_matrix_linspace"),
        "identity": ({"size": INT64}, MatrixType(T), "sigil_matrix_eye"),
        "join": (
            {"operation": STRING, "matrices": CollectionType("list", MatrixType(T)), "axis": INT64, "stacked": INT32},
            MatrixType(T),
            "sigil_matrix_join",
        ),
        "nest": ({"operation": STRING, "values": _V}, _MATRIX_RESULT, "sigil_matrix_nest"),
        "flat": ({"operation": STRING, "values": _V, "shape": INDICES}, _MATRIX_RESULT, "sigil_matrix_flat"),
        "combine": (
            {"operation": STRING, "kind": INT32, "left": MatrixType(_V), "right": MatrixType(_V)},
            _MATRIX_RESULT,
            "sigil_matrix_combine",
        ),
        "product": (
            {"operation": STRING, "left": MatrixType(_V), "right": MatrixType(_V)},
            _MATRIX_RESULT,
            "sigil_matrix_product",
        ),
        "pair": (
            {"operation": STRING, "kind": INT32, "left": MatrixType(T), "right": MatrixType(T)},
            MatrixType(T),
            "sigil_matrix_pair",
        ),
        "compare": (
            {"operation": STRING, "kind": INT32, "left": MatrixType(T), "right": MatrixType(T)},
            MatrixType(BOOL),
            "sigil_matrix_pair",
        ),
        "choose": (
            {"mask": MatrixType(BOOL), "when_true": MatrixType(T), "when_false": MatrixType(T)},
            MatrixType(T),
            "sigil_matrix_where",
        ),
        "close": (
            {"a": MatrixType(T), "b": MatrixType(T), "rtol": FLOAT64, "atol": FLOAT64},
            MatrixType(BOOL),
            "sigil_matrix_isclose",
        ),
        "test": ({"operation": STRING, "finite": BOOL, "m": MatrixType(T)}, MatrixType(BOOL), "sigil_matrix_test"),
    },
    # Each takes the matrices as float64. `epsilon` is the distance between two numbers of the type that they had.
    "std.numbers.linalg": {
        "solved": (
            {"a": MatrixType(FLOAT64), "b": MatrixType(FLOAT64), "epsilon": FLOAT64},
            OptionType(MatrixType(FLOAT64)),
            "sigil_linalg_solve",
        ),
        "closest": (
            {"a": MatrixType(FLOAT64), "b": MatrixType(FLOAT64), "epsilon": FLOAT64},
            OptionType(MatrixType(FLOAT64)),
            "sigil_linalg_least_squares",
        ),
        "product_of": ({"a": MatrixType(FLOAT64)}, FLOAT64, "sigil_linalg_determinant"),
        "rows_of": ({"a": MatrixType(FLOAT64), "epsilon": FLOAT64}, INT64, "sigil_linalg_rank"),
        "length_of": ({"a": MatrixType(FLOAT64)}, FLOAT64, "sigil_linalg_norm"),
        "narrowed": ({"a": MatrixType(FLOAT64)}, MatrixType(FLOAT32), "sigil_linalg_narrow"),
    },
    "std.numbers.random": {
        "system_seed": ({}, INT64, "sigil_entropy_seed"),
        "secure_bytes": ({"count": INT64}, ResultType(BYTES, RANDOM_ERROR), "sigil_entropy_bytes"),
    },
    # Every function here takes and returns float64, so its entry only names the parameters.
    "std.numbers.math": {
        name: (dict.fromkeys(parameters, FLOAT64), FLOAT64, lowering)
        for name, (parameters, lowering) in {
            "sqrt": (("x",), "llvm.sqrt"),
            "cbrt": (("x",), "cbrt"),
            "hypot": (("x", "y"), "hypot"),
            "pow": (("x", "y"), "llvm.pow"),
            "floor": (("x",), "llvm.floor"),
            "ceil": (("x",), "llvm.ceil"),
            "trunc": (("x",), "llvm.trunc"),
            "round": (("x",), "llvm.rint"),
            "exp": (("x",), "llvm.exp"),
            "log": (("x",), "llvm.log"),
            "log2": (("x",), "llvm.log2"),
            "log10": (("x",), "llvm.log10"),
            "sin": (("x",), "llvm.sin"),
            "cos": (("x",), "llvm.cos"),
            "tan": (("x",), "tan"),
            "asin": (("x",), "asin"),
            "acos": (("x",), "acos"),
            "atan": (("x",), "atan"),
            "atan2": (("y", "x"), "atan2"),
        }.items()
    },
}
PRIVATE: Names = frozenset(
    {("std.numbers.random", "system_seed")}
    | {
        (module, name)
        for module in ("std.numbers.matrix", "std.numbers.linalg", "std.numbers.stats")
        for name in FUNCTIONS[module]
    }
)
PURE: Names = frozenset(
    (module, name)
    for module in ("std.numbers.math", "std.numbers.matrix", "std.numbers.linalg", "std.numbers.stats")
    for name in FUNCTIONS[module]
)


def result_member(codegen_name: str, signature: FunctionType, given: Sequence[SemanticType | None]) -> SemanticType:
    """The result of a call: a function that takes a list or a matrix can give the same kind of value back.

    The result stays a Union when the types of the arguments do not say which member it is.
    """
    kinds = [given[signature.parameter_names.index(parameter)] for parameter in _DECIDED_BY.get(codegen_name, ())]
    if not kinds or any(kind is None or isinstance(kind, (UnionType, JunctionType, UnknownType)) for kind in kinds):
        return signature.returns
    returns = signature.returns
    union = returns.success if isinstance(returns, ResultType) else returns
    member: SemanticType = FLOAT64
    if isinstance(kinds[0], CollectionType):
        member = CollectionType("list", FLOAT64)
    elif isinstance(kinds[0], MatrixType):
        narrow = MatrixType(FLOAT32)
        keeps = narrow in component_types(union) and all(kind == narrow for kind in kinds)
        member = narrow if keeps else MatrixType(FLOAT64)
    return ResultType(member, returns.error) if isinstance(returns, ResultType) else member
