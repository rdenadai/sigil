"""Types of values that the runtime owns: tasks, matrices, files, processes and workers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from src.analyzer.types.base import SemanticType


@dataclass(frozen=True, slots=True, eq=False)
class HandleType(SemanticType):
    """Compiler-owned value that the runtime counts. Only an enum and a matrix have ==, a print form and a hash."""

    # The name that messages use, and the prefix of the C functions `<prefix>_retain` and `<prefix>_release`.
    kind: ClassVar[str]
    runtime: ClassVar[str]


@dataclass(frozen=True, slots=True, eq=False)
class TaskType(HandleType):
    """Compiler-owned handle for a cold or running async computation."""

    kind: ClassVar[str] = "Task"
    runtime: ClassVar[str] = "sigil_task"
    result: SemanticType

    def __init__(self, result: SemanticType) -> None:
        object.__setattr__(self, "name", f"Task[{result}]")
        object.__setattr__(self, "result", result)


@dataclass(frozen=True, slots=True, eq=False)
class MatrixType(HandleType):
    """A numeric matrix. Its shape belongs to the value, not to the type."""

    kind: ClassVar[str] = "Matrix"
    runtime: ClassVar[str] = "sigil_matrix"
    element: SemanticType

    def __init__(self, element: SemanticType) -> None:
        object.__setattr__(self, "name", f"Matrix[{element}]")
        object.__setattr__(self, "element", element)


@dataclass(frozen=True, slots=True, eq=False)
class TcpStreamType(HandleType):
    """The TCP connection that std.network.net opens."""

    kind: ClassVar[str] = "TcpStream"
    runtime: ClassVar[str] = "sigil_stream"


@dataclass(frozen=True, slots=True, eq=False)
class TcpListenerType(HandleType):
    """A port at which std.network.net accepts clients."""

    kind: ClassVar[str] = "TcpListener"
    runtime: ClassVar[str] = "sigil_listener"


@dataclass(frozen=True, slots=True, eq=False)
class ChildType(HandleType):
    """A child process that std.system.process started."""

    kind: ClassVar[str] = "Child"
    runtime: ClassVar[str] = "sigil_process_child"


@dataclass(frozen=True, slots=True, eq=False)
class PipeType(HandleType):
    """A pipe to the stdin, stdout or stderr of a child process. It shares the stream code of TcpStream."""

    kind: ClassVar[str] = "Pipe"
    runtime: ClassVar[str] = "sigil_stream"


@dataclass(frozen=True, slots=True, eq=False)
class SharedBufferType(HandleType):
    """Bytes that several processes map, from std.system.shared."""

    kind: ClassVar[str] = "SharedBuffer"
    runtime: ClassVar[str] = "sigil_shared_buffer"


@dataclass(frozen=True, slots=True, eq=False)
class FileHandleType(HandleType):
    """The open file or memory buffer behind the classes File and Buffer of std.files.io."""

    kind: ClassVar[str] = "FileHandle"
    runtime: ClassVar[str] = "sigil_file"


@dataclass(frozen=True, slots=True, eq=False)
class GzipStreamType(HandleType):
    """The state of zlib behind the Compressor and the Decompressor of std.files.gzip."""

    kind: ClassVar[str] = "Stream"
    runtime: ClassVar[str] = "sigil_gzip_stream"


@dataclass(frozen=True, slots=True, eq=False)
class ArchivePackerType(HandleType):
    """The compression and the encryption of an entry that std.files.archive writes into a ZIP."""

    kind: ClassVar[str] = "Packer"
    runtime: ClassVar[str] = "sigil_archive_packer"


@dataclass(frozen=True, slots=True, eq=False)
class DigestStateType(HandleType):
    """What a digest of std.files.digest knows of the data so far."""

    kind: ClassVar[str] = "State"
    runtime: ClassVar[str] = "sigil_digest_state"


@dataclass(frozen=True, slots=True, eq=False)
class WeakCellType(HandleType):
    """What every Weak of one object shares: its address, until it is gone."""

    kind: ClassVar[str] = "Cell"
    runtime: ClassVar[str] = "sigil_weak_cell"


@dataclass(frozen=True, slots=True, eq=False)
class SqliteConnectionType(HandleType):
    """The database behind the classes of std.data.sqlite."""

    kind: ClassVar[str] = "Connection"
    runtime: ClassVar[str] = "sigil_sqlite_connection"


@dataclass(frozen=True, slots=True, eq=False)
class SqliteRequestType(HandleType):
    """What a program asks of a database, with the answer. That of `begin` is the transaction."""

    kind: ClassVar[str] = "Request"
    runtime: ClassVar[str] = "sigil_sqlite_request"


# What qualified_codegen_name puts before the names of std.concurrent.worker.
_WORKER_PREFIX = "sigil_module_3_std_10_concurrent_6_worker___"


@dataclass(frozen=True, slots=True, eq=False)
class WorkerHandleType(HandleType):
    """A handle of std.concurrent.worker. It names the type of the values that cross between the workers."""

    element: SemanticType

    def __init__(self, element: SemanticType) -> None:
        object.__setattr__(self, "name", f"{_WORKER_PREFIX}{self.kind}[{element}]")
        object.__setattr__(self, "element", element)


@dataclass(frozen=True, slots=True, eq=False, init=False)
class WorkerType(WorkerHandleType):
    """A started worker. The element is what a join gives."""

    kind: ClassVar[str] = "Worker"
    runtime: ClassVar[str] = "sigil_worker"


@dataclass(frozen=True, slots=True, eq=False, init=False)
class SenderType(WorkerHandleType):
    """The sending end of a channel."""

    kind: ClassVar[str] = "Sender"
    runtime: ClassVar[str] = "sigil_sender"


@dataclass(frozen=True, slots=True, eq=False, init=False)
class ReceiverType(WorkerHandleType):
    """The receiving end of a channel. One worker has it at a time."""

    kind: ClassVar[str] = "Receiver"
    runtime: ClassVar[str] = "sigil_receiver"
