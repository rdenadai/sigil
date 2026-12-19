"""C symbols that the compiler and its runtime use, which extern declarations must not disturb."""

from __future__ import annotations

# C functions that generated code declares itself, as (parameters, return) LLVM type keys. Codegen
# declares them from this table, so an import of one must declare the same LLVM function.
COMPILER_C_FUNCTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "abort": ((), "void"),
    "atoi": (("pointer",), "i32"),
    "free": (("pointer",), "void"),
    "malloc": (("i64",), "pointer"),
    "putchar": (("i32",), "i32"),
    "strcmp": (("pointer", "pointer"), "i32"),
}

__all__ = ["COMPILER_C_FUNCTIONS"]
