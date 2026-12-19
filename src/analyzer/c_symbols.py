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

# Symbols that the C runtime, async runtime included, takes from the C library: `nm -u` of its objects, without
# the symbols they define and without names that start with `_`. glibc's `__isoc23_` aliases count as the plain
# name. A test rebuilds the runtime and checks this list.
RUNTIME_C_SYMBOLS = frozenset(
    {
        "abort", "aligned_alloc", "atexit", "calloc", "dup2", "fflush", "fgetc", "fprintf", "fputc", "fputs", "free",
        "fwrite", "malloc", "memchr", "memcmp", "memcpy", "memmove", "memset", "mmap", "mprotect", "munmap", "printf",
        "putchar", "puts", "realloc", "snprintf", "stderr", "stdin", "stdout", "strcasecmp", "strcmp", "strlen",
        "strncmp", "strtod", "strtoll", "sysconf", "uv_close", "uv_loop_close", "uv_loop_init", "uv_run",
        "uv_timer_init", "uv_timer_start", "uv_timer_stop", "uv_update_time",
    }
)  # fmt: skip
# An export with one of these names would replace the C function the compiled program calls.
RESERVED_C_SYMBOLS = RUNTIME_C_SYMBOLS | COMPILER_C_FUNCTIONS.keys()

__all__ = ["COMPILER_C_FUNCTIONS", "RESERVED_C_SYMBOLS", "RUNTIME_C_SYMBOLS"]
