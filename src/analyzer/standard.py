"""Native exports of bundled standard modules, independent of LLVM."""

from src.analyzer.symbols import FunctionSymbol, qualified_codegen_name
from src.analyzer.types import FLOAT64, FunctionType

# Each entry maps a name to its parameter names and its lowering: an LLVM intrinsic, or a C symbol.
_NATIVE_FUNCTIONS = {
    "std.math": {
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
    }
}


def standard_functions(module_name: str) -> tuple[FunctionSymbol, ...]:
    symbols = []
    for name, (parameters, lowering) in _NATIVE_FUNCTIONS.get(module_name, {}).items():
        signature = FunctionType(name, (FLOAT64,) * len(parameters), FLOAT64, parameters)
        symbols.append(
            FunctionSymbol(
                name,
                signature,
                signature=signature,
                codegen_name=qualified_codegen_name(module_name, name),
                native_intrinsic=lowering,
            )
        )
    return tuple(symbols)
