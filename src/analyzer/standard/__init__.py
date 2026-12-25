"""Native exports of bundled standard modules, independent of LLVM: a file for each domain of std."""

from __future__ import annotations

from src.analyzer.standard import chrono, concurrent, data, files, formats, language, network, numbers, system
from src.analyzer.standard.concurrent import WORKER_ERROR
from src.analyzer.standard.data import (
    DATABASE_CONNECTION,
    DATABASE_GIVEN,
    DATABASE_REQUEST,
    DATABASE_ROW,
    DATABASE_VALUE,
)
from src.analyzer.standard.formats import REGEX_ERROR
from src.analyzer.standard.network import NET_ERROR, TCP_LISTENER, TCP_STREAM, called_form
from src.analyzer.standard.numbers import FLOAT_MODULES, MATRIX_ERROR, RANDOM_ERROR, result_member
from src.analyzer.standard.shared import FILE_HANDLE, FILE_INFO, IO_ERROR, Defaults, Entries, Handles
from src.analyzer.standard.system import CHILD, EXIT_STATUS, PIPE, PROCESS_ERROR, SHARED_BUFFER, SHARED_ERROR
from src.analyzer.symbols import FunctionSymbol, HandleSymbol, qualified_codegen_name
from src.analyzer.type_parts import component_types
from src.analyzer.types import FunctionType, SemanticType, TypeParameterType

# The error records that main can return, with the word that names them on stderr.
STD_ERRORS: dict[SemanticType, str] = {
    IO_ERROR: "io",
    NET_ERROR: "net",
    PROCESS_ERROR: "process",
    SHARED_ERROR: "shared",
    WORKER_ERROR: "worker",
    MATRIX_ERROR: "matrix",
    RANDOM_ERROR: "random",
}
_DOMAINS = (language, numbers, data, formats, files, system, chrono, concurrent, network)
_NATIVE_FUNCTIONS: dict[str, Entries] = {
    module: entries for domain in _DOMAINS for module, entries in domain.FUNCTIONS.items()
}
# Natives that only the Sigil file of their module calls, because they need default values or back a method.
_PRIVATE_NATIVES = frozenset(name for domain in _DOMAINS for name in domain.PRIVATE)
# Natives that stop the calling thread, so async code cannot reach them.
_BLOCKING = files.BLOCKING | data.BLOCKING | network.BLOCKING
_DEFAULTS: Defaults = files.DEFAULTS | network.DEFAULTS
_HANDLES: Handles = formats.HANDLES | data.HANDLES | system.HANDLES | concurrent.HANDLES | network.HANDLES
_PRIVATE_HANDLES: Handles = language.PRIVATE_HANDLES | data.PRIVATE_HANDLES | files.PRIVATE_HANDLES

# Natives that end the value of a `linear` or `affine` variable, which is their first argument.
FINISHING_NATIVES = frozenset({"sigil_stream_close", "sigil_listener_stop"})

# Natives whose result depends only on their arguments.
PURE_NATIVES = frozenset(
    qualified_codegen_name(module_name, name)
    for domain in (language, numbers, data, formats, files)
    for module_name, name in domain.PURE
)
_READS_BUFFER = frozenset(
    qualified_codegen_name("std.files.io", name) for name in ("buffer_text", "buffer_content", "buffer_size")
)


def changes_its_argument(native: str) -> bool:
    """Whether a native of PURE_NATIVES moves or changes its first argument."""
    if native == qualified_codegen_name("std.formats.binary", "append_bytes"):
        return True
    return native.startswith(qualified_codegen_name("std.files.io", "buffer_")) and native not in _READS_BUFFER


def _type_parameters(signature: FunctionType) -> tuple[str, ...]:
    parts = component_types(signature)
    return tuple(sorted({part.name for part in parts if isinstance(part, TypeParameterType)}))


def standard_functions(module_name: str) -> tuple[FunctionSymbol, ...]:
    symbols = []
    for name, (parameters, returns, lowering) in _NATIVE_FUNCTIONS.get(module_name, {}).items():
        effects = frozenset({"Blocking"} if (module_name, name) in _BLOCKING else ())
        last = _DEFAULTS.get((module_name, name), ())
        defaults = (*(None,) * (len(parameters) - len(last)), *last) if last else ()
        signature = FunctionType(
            name, tuple(parameters.values()), returns, tuple(parameters), defaults=defaults, effects=effects
        )
        symbols.append(
            FunctionSymbol(
                name,
                signature,
                signature=signature,
                type_parameters=_type_parameters(signature),
                codegen_name=qualified_codegen_name(module_name, name),
                native_intrinsic=lowering,
                is_private_native=(module_name, name) in _PRIVATE_NATIVES,
            )
        )
    return tuple(symbols)


# What `standard_types` makes the symbols of a module from. Only the types of a worker have type parameters.
_TYPES = {
    module: [
        (name, kind, codegen_name, is_private, _type_parameters(FunctionType("handle", (kind,))))
        for table, is_private in ((_HANDLES, False), (_PRIVATE_HANDLES, True))
        for name, kind, codegen_name in table.get(module, ())
    ]
    for module in _HANDLES | _PRIVATE_HANDLES
}


def standard_types(module_name: str) -> tuple[HandleSymbol, ...]:
    if module_name not in _TYPES:
        return ()
    return tuple(
        [
            HandleSymbol(name, kind, codegen_name=codegen, is_private_native=is_private, type_parameters=parameters)
            for name, kind, codegen, is_private, parameters in _TYPES[module_name]
        ]
    )


__all__ = [
    "CHILD",
    "DATABASE_CONNECTION",
    "DATABASE_GIVEN",
    "DATABASE_REQUEST",
    "DATABASE_ROW",
    "DATABASE_VALUE",
    "EXIT_STATUS",
    "FILE_HANDLE",
    "FILE_INFO",
    "FINISHING_NATIVES",
    "FLOAT_MODULES",
    "IO_ERROR",
    "MATRIX_ERROR",
    "NET_ERROR",
    "PIPE",
    "PROCESS_ERROR",
    "PURE_NATIVES",
    "RANDOM_ERROR",
    "REGEX_ERROR",
    "SHARED_BUFFER",
    "SHARED_ERROR",
    "STD_ERRORS",
    "TCP_LISTENER",
    "TCP_STREAM",
    "WORKER_ERROR",
    "called_form",
    "changes_its_argument",
    "result_member",
    "standard_functions",
    "standard_types",
]
