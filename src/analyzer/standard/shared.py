"""What the natives of several domains have in common, and the shape of the table of a domain."""

from __future__ import annotations

from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    BYTE,
    INT64,
    NONE,
    ClassType,
    CollectionType,
    FileHandleType,
    RecordType,
    ResultType,
    SemanticType,
    TypeParameterType,
)
from src.analyzer.types.handles import HandleType
from src.parser.schema import ASTNode, ASTType

# Each entry maps a name to its parameters, its return type, and its lowering: an LLVM intrinsic, or a C symbol.
type Entries = dict[str, tuple[dict[str, SemanticType], SemanticType, str]]
type Natives = dict[str, Entries]
# Pairs of a module and one of its natives.
type Names = frozenset[tuple[str, str]]
# The types of a module that only natives make: the name, the type, and the name in the generated code.
type Handles = dict[str, tuple[tuple[str, SemanticType, str], ...]]
# The defaults of the last parameters of a native.
type Defaults = dict[tuple[str, str], tuple[ASTNode, ...]]
NO = ASTNode(ASTType.BOOLEAN_LITERAL, "false")
NOT_GIVEN = ASTNode(ASTType.STRING_LITERAL, "")

# The records that the std modules declare and natives return. Their C layout is in src/runtime/std/.
IO_ERROR = RecordType(qualified_codegen_name("std.files.io", "IoError"))
FILE_INFO = RecordType(qualified_codegen_name("std.files.fs", "FileInfo"))
DURATION = ClassType(qualified_codegen_name("std.chrono.time", "Duration"))
FILE_HANDLE = FileHandleType(qualified_codegen_name("std.files.io", "FileHandle"))
BYTES = CollectionType("list", BYTE)
APPEND_BYTES = (
    {"target": BYTES, "source": BYTES, "start": INT64, "end": INT64},
    NONE,
    "sigil_encoding_append_bytes",
)
INDICES = CollectionType("list", INT64)
# The type parameter of a native that works on every type. Its C function takes the type-ops descriptor of the type
# first, and pointers to the values.
T = TypeParameterType("T")


def io_result(success: SemanticType) -> ResultType:
    return ResultType(success, IO_ERROR)


def handles(*types: HandleType) -> tuple[tuple[str, SemanticType, str], ...]:
    """Types that a module has under their own names."""
    return tuple((handle.kind, handle, handle.name) for handle in types)
