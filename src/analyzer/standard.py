"""Native exports of bundled standard modules, independent of LLVM."""

from src.analyzer.symbols import FunctionSymbol, qualified_codegen_name
from src.analyzer.types import FLOAT64, FunctionType

_INTRINSICS = {
    "std.math": {
        "sqrt": "llvm.sqrt",
        "floor": "llvm.floor",
        "ceil": "llvm.ceil",
        "trunc": "llvm.trunc",
        "round": "llvm.rint",
    }
}


def standard_functions(module_name: str) -> tuple[FunctionSymbol, ...]:
    symbols = []
    for name, intrinsic in _INTRINSICS.get(module_name, {}).items():
        signature = FunctionType(name, (FLOAT64,), FLOAT64, ("x",))
        symbols.append(
            FunctionSymbol(
                name,
                signature,
                signature=signature,
                codegen_name=qualified_codegen_name(module_name, name),
                native_intrinsic=intrinsic,
            )
        )
    return tuple(symbols)
