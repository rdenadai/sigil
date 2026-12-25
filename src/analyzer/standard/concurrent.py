"""Natives of std.concurrent."""

from __future__ import annotations

from src.analyzer.standard.shared import Entries, Handles, Names, Natives, T
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    INT32,
    NONE,
    FunctionType,
    OptionType,
    ReceiverType,
    RecordType,
    ResultType,
    SemanticType,
    SenderType,
    TaskType,
    TupleType,
    TypeParameterType,
    WorkerType,
)

WORKER_ERROR = RecordType(qualified_codegen_name("std.concurrent.worker", "WorkerError"))


def _worker_functions() -> Entries:
    """The natives of std.concurrent.worker. src/analyzer/workers.py adds the parameters of the entry."""
    argument, returned = TypeParameterType("A"), TypeParameterType("R")
    functions: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "spawn": (
            {"entry": FunctionType("callable", (argument,), returned)},
            ResultType(WorkerType(returned), WORKER_ERROR),
        ),
        "join": ({"worker": WorkerType(returned)}, TaskType(ResultType(returned, WORKER_ERROR))),
        "cancel": ({"worker": WorkerType(returned)}, NONE),
        "channel": ({"capacity": INT32}, ResultType(TupleType((SenderType(T), ReceiverType(T))), WORKER_ERROR)),
        "send": ({"sender": SenderType(T), "value": T}, TaskType(ResultType(NONE, WORKER_ERROR))),
        "recv": ({"receiver": ReceiverType(T)}, TaskType(ResultType(OptionType(T), WORKER_ERROR))),
        "close": ({"sender": SenderType(T)}, NONE),
        "cpu_count": ({}, INT32),
    }
    return {name: (*signature, f"sigil_worker_{name}") for name, signature in functions.items()}


FUNCTIONS: Natives = {
    "std.concurrent.worker": _worker_functions(),
    "std.concurrent.tasks": {"run_group": ({"work": TaskType(T)}, NONE, "sigil_task_run_group")},
}
PRIVATE: Names = frozenset({("std.concurrent.tasks", "run_group")})
HANDLES: Handles = {
    "std.concurrent.worker": tuple(
        (handle.kind, handle, qualified_codegen_name("std.concurrent.worker", handle.kind))
        for handle in (WorkerType(TypeParameterType("R")), SenderType(T), ReceiverType(T))
    )
}
